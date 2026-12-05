"""What a host's deployment stops at a log rotation (:class:`ServiceProcess`, :class:`LogRotation`).

The corpus's systemd unit templates say what each unit runs: ``panda_httpd.service`` starts httpd, whose WSGI daemon
processes run ``pandaserver/server/panda.py``; ``panda_daemon.service`` runs ``master_systemd.py``.  Which logrotate
stanza a host runs, and its units where they differ, is the host's: the instance record's ``deployment`` holds them
as taken.  Production's server machines rotate ``/var/log/panda/*log`` by a stanza Puppet writes, not the corpus's
template, and its ``postrotate`` runs ``systemctl stop panda.service`` -- which stops the units ``PartOf`` it.

The record's ``deployment``: ``taken`` (by whom, where, when, how), ``host`` and ``date``, ``files`` (a host path to
its text: logrotate stanzas under ``/etc/logrotate.d/``, units under ``/etc/systemd/system/``), ``enabled`` (the
host's enabled units).
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import TYPE_CHECKING, Any, NamedTuple, Optional

from bamboo.codemap.models import (
    SERVICE_ROUTED,
    SERVICE_STARTED_IN,
    SOURCE_TAKEN,
    SOURCE_TEMPLATE,
    LogRotation,
    MapFragment,
    RotationStop,
    ServiceProcess,
    ServiceRun,
    SourceModule,
    StopReach,
)
from bamboo.codemap.panda import endpoints, streamfiles
from bamboo.codemap.panda.recognizers.logfile import SERVICE_PACKAGES

if TYPE_CHECKING:
    from bamboo.codemap import reach
    from bamboo.codemap.calls import Calls

#: Where the corpus keeps its templates, and its systemd units' (pyproject: installed under ``etc/systemd/system``).
TEMPLATES = streamfiles.TEMPLATES
SYSTEMD = f"{TEMPLATES}/systemd"
#: A template's installed name loses this (package/hatch_build.py).
_TEMPLATE_SUFFIX = re.compile(r"(\.exe)*\.template$")
UNITS_DIR = "/etc/systemd/system/"
LOGROTATE_DIR = "/etc/logrotate.d/"

_PERIODS = frozenset({"hourly", "daily", "weekly", "monthly", "yearly"})
#: ``systemctl stop U`` (``restart`` stops too); ``start`` stops nothing.
_SYSTEMCTL = re.compile(r"^(?:\S*/)?systemctl\s+(stop|restart|start|reload)\s+(\S+)")
#: A postrotate command that stops no process.
_NOT_A_STOP = re.compile(r"^(?:\S*/)?(?:find|renice|sleep|echo|true|gzip|chmod|chown|rm|touch)\b")
_HTTPD = re.compile(r"(?:^|[\s/'\"])httpd\b(?P<args>[^'\"]*?)\s-k\s+start\b")
_CONF_FLAG = re.compile(r"(?:^|\s)-f\s+(\S+)")
_WSGI_DAEMON = re.compile(r"^\s*WSGIDaemonProcess\s+(\S+)")
_WSGI_GROUP = re.compile(r"^\s*WSGIProcessGroup\s+(\S+)")
_WSGI_SCRIPT = re.compile(r"^\s*WSGIScriptAlias(?:Match)?\s+\S+\s+(\S+)")

PREMISE_TAKEN = "{file} as taken on {host}, {date}"
PREMISE_TEMPLATE = "{file} as the corpus template {template} writes it"
PREMISE_ENABLED = "{unit} enabled on {host}"
PREMISE_NOT_ENABLED = "{unit} not enabled on {host}: the record does not say which machines run it"
PREMISE_ROUTED = "the routing of {entry} names the endpoint, and its process runs it"
PREMISE_STARTED_IN = "a process or a thread started in a unit's process stays in that unit"
PREMISE_PART_OF = "systemd stops a unit with the unit it is PartOf"
PREMISE_WSGI = "httpd's stop ends the processes it runs its WSGI scripts in"
#: :attr:`ServiceProcess.service_premises`.
PREMISE_SERVICE = (
    "{entry} is under {package}: the process is {service}'s, whose processes the log files' services read as "
    "importing what {package}'s modules import"
)
#: How systemd stops a unit's processes, by its KillMode.
PREMISE_KILL = {
    "control-group": "systemd sends {signal} to every process of {unit}",
    "mixed": "systemd sends {signal} to the main process of {unit}, and SIGKILL to the rest at the stop's end",
    "process": "systemd sends {signal} to the main process of {unit} only",
    "none": "systemd sends no signal to {unit}'s processes",
}


class Deployment(NamedTuple):
    """The instance record's ``deployment``: what a host runs, as taken."""

    taken: str
    host: str
    date: str
    files: dict[str, str]
    enabled: list[str]


def read_deployment(path: Optional[Path]) -> Optional[Deployment]:
    """The ``deployment`` of the instance record at *path*; ``None`` where it holds none."""
    if path is None:
        return None
    held = json.loads(Path(path).read_text()).get("deployment")
    if not held:
        return None
    return Deployment(
        taken=str(held.get("taken", "")),
        host=str(held.get("host", "the host")),
        date=str(held.get("date", "")),
        files={str(file): str(text) for file, text in held.get("files", {}).items()},
        enabled=sorted(str(one) for one in held.get("enabled", [])),
    )


class _Unit(NamedTuple):
    name: str
    lines: list[str]
    source: str
    #: The template it is read from, or the host path it was taken from.
    file: str


def _units(source_root: Optional[Path], deployment: Optional[Deployment]) -> dict[str, _Unit]:
    """Every unit by name: the host's where the record holds it, else the corpus template installed under it."""
    found: dict[str, _Unit] = {}
    if source_root is not None and (source_root / SYSTEMD).is_dir():
        for path in sorted((source_root / SYSTEMD).glob("*.template")):
            name = _TEMPLATE_SUFFIX.sub("", path.name)
            found[name] = _Unit(name, path.read_text().splitlines(), SOURCE_TEMPLATE, f"{SYSTEMD}/{path.name}")
    for file, text in (deployment.files if deployment else {}).items():
        if file.startswith(UNITS_DIR):
            name = file[len(UNITS_DIR) :]
            found[name] = _Unit(name, text.splitlines(), SOURCE_TAKEN, file)
    return found


def _directives(lines: list[str]) -> list[tuple[int, str, str]]:
    """``(line, key, value)`` of each ``Key=value`` line of a unit, a line ending in ``\\`` joined to the next; comments
    and section headers left out."""
    found = []
    held: Optional[tuple[int, str]] = None
    for number, line in enumerate(lines, 1):
        text = line.strip()
        if held is not None:
            text = held[1] + " " + text
            number = held[0]
            held = None
        if text.endswith("\\"):
            held = (number, text[:-1].rstrip())
            continue
        if not text or text.startswith(("#", ";", "[")) or "=" not in text:
            continue
        key, _, value = text.partition("=")
        found.append((number, key.strip(), value.strip()))
    return found


def _last(directives: list[tuple[int, str, str]], key: str, default: str) -> str:
    values = [value for _, one, value in directives if one == key]
    return values[-1] if values else default


def _template_of(source_root: Path, host_file: str) -> Optional[Path]:
    """The corpus template a host file is installed from: the one whose name begins with the file's and a dot."""
    name = host_file.rsplit("/", 1)[-1]
    held = sorted(
        path
        for path in (source_root / TEMPLATES).rglob("*.template")
        if path.name.startswith(name + ".") or _TEMPLATE_SUFFIX.sub("", path.name) == name
    )
    return held[0] if len(held) == 1 else None


def _host_text(
    source_root: Optional[Path], deployment: Optional[Deployment], host_file: str
) -> Optional[tuple[list[str], str, list[str]]]:
    """``(lines, file read, premises)`` of a host file: as taken where the record holds it, else its template."""
    if deployment is not None and host_file in deployment.files:
        return deployment.files[host_file].splitlines(), host_file, []
    if source_root is None:
        return None
    template = _template_of(source_root, host_file)
    if template is None:
        return None
    spelled = template.relative_to(source_root).as_posix()
    return (
        template.read_text().splitlines(),
        spelled,
        [PREMISE_TEMPLATE.format(file=host_file, template=spelled)],
    )


def _wsgi_entries(
    source_root: Optional[Path],
    deployment: Optional[Deployment],
    conf: str,
    files: list[str],
) -> list[tuple[str, list[str], list[str]]]:
    """``(entry, through, premises)`` for each script the conf's WSGI aliases route to.  httpd runs it in the daemon
    processes of the conf's process group, else in its own: either way its stop ends them.  The daemon's line is in
    *through* where the conf names one group, of a daemon it declares."""
    read = _host_text(source_root, deployment, conf)
    if read is None:
        return []
    lines, spelled, premises = read
    daemons = {m.group(1): number for number, line in enumerate(lines, 1) if (m := _WSGI_DAEMON.match(line))}
    groups = {m.group(1) for line in lines if (m := _WSGI_GROUP.match(line))}
    daemon = [f"{spelled}:{daemons[group]}" for group in groups if group in daemons] if len(groups) == 1 else []
    found = []
    for number, line in enumerate(lines, 1):
        held = _WSGI_SCRIPT.match(line)
        entry = streamfiles._entry(held.group(1), files) if held else None
        if entry is not None:
            found.append((entry, [*daemon, f"{spelled}:{number}"], premises + [PREMISE_WSGI]))
    return found


def service_processes(
    source_root: Optional[Path], modules: list[SourceModule], deployment: Optional[Deployment]
) -> list[ServiceProcess]:
    """Every unit's ``ExecStart`` running a corpus file: a python script, or httpd's WSGI daemons' scripts."""
    files = sorted(module.rel_path for module in modules)
    found = []
    for unit in sorted(_units(source_root, deployment).values()):
        directives = _directives(unit.lines)
        common: dict[str, Any] = {
            "unit": unit.name,
            "source": unit.source,
            "template": unit.file if unit.source == SOURCE_TEMPLATE else "",
            "kill_mode": _last(directives, "KillMode", "control-group"),
            "kill_signal": _last(directives, "KillSignal", "SIGTERM"),
        }
        environment = [value.lstrip("-") for _, key, value in directives if key == "EnvironmentFile"]
        for number, key, value in directives:
            if key != "ExecStart":
                continue
            for script in streamfiles._SCRIPT.finditer(value):
                entry = streamfiles._entry(script.group(1), files)
                if entry is not None:
                    found.append(ServiceProcess(**common, **_service(entry), line=number, entry=entry, name="python"))
            httpd = _HTTPD.search(value)
            if httpd is None:
                continue
            conf, through, premises = _conf(source_root, deployment, httpd.group("args"), environment)
            for entry, more, said in _wsgi_entries(source_root, deployment, conf, files) if conf else []:
                found.append(
                    ServiceProcess(
                        **common,
                        **_service(entry),
                        line=number,
                        entry=entry,
                        name="httpd",
                        through=through + more,
                        premises=premises + said,
                    )
                )
    return found


def _service(entry: str) -> dict[str, Any]:
    """:attr:`ServiceProcess.service` and its premises: the service whose package holds *entry*."""
    for service, package in SERVICE_PACKAGES:
        if entry.startswith(package):
            said = PREMISE_SERVICE.format(entry=entry, package=package, service=service)
            return {"service": service, "service_premises": [said]}
    return {}


def _conf(
    source_root: Optional[Path], deployment: Optional[Deployment], args: str, environment: list[str]
) -> tuple[str, list[str], list[str]]:
    """``(conf, through, premises)``: the conf httpd is given by ``-f``, through ``$OPTIONS`` from the unit's
    environment files where the command names it."""
    if held := _CONF_FLAG.search(args):
        return held.group(1), [], []
    if "$OPTIONS" not in args and "${OPTIONS}" not in args:
        return "", [], []
    for file in environment:
        read = _host_text(source_root, deployment, file)
        if read is None:
            continue
        lines, spelled, premises = read
        for number, line in enumerate(lines, 1):
            assigned = streamfiles._ASSIGN.match(line)
            if assigned is None or assigned.group(1) != "OPTIONS":
                continue
            value = next((one for one in assigned.groups()[1:] if one is not None), "")
            if held := _CONF_FLAG.search(value):
                return held.group(1), [f"{spelled}:{number}"], premises
    return "", [], []


def log_rotations(
    source_root: Optional[Path], deployment: Optional[Deployment], processes: list[ServiceProcess]
) -> list[LogRotation]:
    """Every logrotate stanza the record's host runs, with the processes each ``postrotate`` stop reaches."""
    if deployment is None:
        return []
    units = _units(source_root, deployment)
    found = []
    for file, text in sorted(deployment.files.items()):
        if file.startswith(LOGROTATE_DIR):
            found += _stanzas(file, text.splitlines(), deployment, units, processes)
    return found


def _stanzas(
    file: str, lines: list[str], deployment: Deployment, units: dict[str, _Unit], processes: list[ServiceProcess]
) -> list[LogRotation]:
    found: list[LogRotation] = []
    current: Optional[LogRotation] = None
    script = False
    for number, line in enumerate(lines, 1):
        text = line.strip()
        if not text or text.startswith("#"):
            continue
        if current is None:
            if text.endswith("{"):
                current = LogRotation(
                    file=file, line=number, source=SOURCE_TAKEN, taken=deployment.taken, logs=text[:-1].split()
                )
            continue
        if script:
            if text == "endscript":
                script = False
            else:
                _postrotate(current, number, text, file, deployment, units, processes)
            continue
        if text == "}":
            found.append(current)
            current = None
        elif text == "postrotate":
            script = True
        elif text in _PERIODS:
            current.period = text
        else:
            current.options.append(text)
    return found


def _postrotate(
    rotation: LogRotation,
    number: int,
    text: str,
    file: str,
    deployment: Deployment,
    units: dict[str, _Unit],
    processes: list[ServiceProcess],
) -> None:
    """Read one ``postrotate`` line into *rotation*: a stop, none, or open."""
    held = _SYSTEMCTL.match(text)
    if held is None:
        if not _NOT_A_STOP.match(text):
            rotation.open.append(f"{number} {text}")
        return
    if held.group(1) not in ("stop", "restart"):
        return
    named = held.group(2) if "." in held.group(2) else held.group(2) + ".service"
    # The unit named, and each unit PartOf it: the line saying so.
    stopped: dict[str, list[str]] = {named: []}
    for unit in units.values():
        for line, key, value in _directives(unit.lines):
            if key == "PartOf" and named in value.split():
                stopped.setdefault(unit.name, []).append(f"{unit.file}:{line}")
    if deployment.enabled:
        stopped = {unit: lines for unit, lines in stopped.items() if unit in deployment.enabled}
    stop = RotationStop(line=number, command=text, units=sorted(stopped))
    taken = PREMISE_TAKEN.format(file=file, host=deployment.host, date=deployment.date)
    for process in processes:
        if process.unit not in stopped:
            continue
        premises = [taken, *_unit_premises(process, deployment)]
        if stopped[process.unit]:
            premises.append(PREMISE_PART_OF)
        premises.append(PREMISE_KILL.get(process.kill_mode, PREMISE_KILL["control-group"]).format(
            signal=process.kill_signal, unit=process.unit
        ))
        stop.reaches.append(
            StopReach(
                process=f"{process.unit}:{process.line}",
                signal=process.kill_signal,
                via=[f"{file}:{number}", *stopped[process.unit]],
                premises=premises + process.premises,
            )
        )
    rotation.stops.append(stop)


def _unit_premises(process: ServiceProcess, deployment: Optional[Deployment]) -> list[str]:
    """The unit *process* is read from, as taken or as its template writes it, and whether the record's host
    enables it."""
    file = UNITS_DIR + process.unit
    if process.source == SOURCE_TAKEN and deployment is not None:
        said = [PREMISE_TAKEN.format(file=file, host=deployment.host, date=deployment.date)]
    else:
        said = [PREMISE_TEMPLATE.format(file=file, template=process.template)]
    if deployment is not None and deployment.enabled:
        held = PREMISE_ENABLED if process.unit in deployment.enabled else PREMISE_NOT_ENABLED
        said.append(held.format(unit=process.unit, host=deployment.host))
    return said


def attach_services(
    fragment: MapFragment,
    calls: Optional["Calls"],
    record: Optional["reach.ReachGraph"],
    deployment: Optional[Deployment],
) -> int:
    """Give each endpoint and each process start the services whose processes run it (:class:`ServiceRun`): an
    endpoint the server's, whose routing names it; a start's targets the unit of each service whose entry's process
    runs the start's owner (:func:`streamfiles._process`).  The number of records given one."""
    by_entry: dict[str, list[ServiceProcess]] = {}
    for process in fragment.service_processes:
        by_entry.setdefault(process.entry, []).append(process)

    def run(process: ServiceProcess, rule: str, said: str) -> ServiceRun:
        premises = [*_unit_premises(process, deployment), *process.premises, said]
        return ServiceRun(process=f"{process.unit}:{process.line}", entry=process.entry, rule=rule, premises=premises)

    given = 0
    for endpoint in fragment.endpoints:
        endpoint.services = [
            run(process, SERVICE_ROUTED, PREMISE_ROUTED.format(entry=process.entry))
            for process in by_entry.get(endpoints.SERVER, [])
        ]
        given += bool(endpoint.services)
    if calls is None or record is None:
        return given
    # The server's process runs the endpoints its routing names, by name: no call of panda.py's body reaches them.
    routed = [endpoint.function for endpoint in fragment.endpoints]
    reached = {
        entry: streamfiles._process(
            entry, calls, record, list(fragment.module_dispatches), routed if entry == endpoints.SERVER else ()
        )
        for entry in by_entry
    }
    for start in fragment.process_starts:
        start.services = [
            run(process, SERVICE_STARTED_IN, PREMISE_STARTED_IN)
            if entry != endpoints.SERVER
            else run(process, SERVICE_STARTED_IN, f"{PREMISE_ROUTED.format(entry=entry)}; {PREMISE_STARTED_IN}")
            for entry, held in sorted(by_entry.items())
            if start.owner in reached[entry]
            for process in held
        ]
        given += bool(start.services)
    return given
