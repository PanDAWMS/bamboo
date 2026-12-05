"""The processes a host's units start, and what its logrotate stanza's postrotate stops (:mod:`deploy`)."""

from __future__ import annotations

import json
from pathlib import Path

from bamboo.codemap import calls as calls_mod
from bamboo.codemap import reach
from bamboo.codemap.models import (
    SERVICE_JEDI,
    SERVICE_ROUTED,
    SERVICE_SERVER,
    SERVICE_STARTED_IN,
    SOURCE_TAKEN,
    SOURCE_TEMPLATE,
    Endpoint,
    MapFragment,
    ReachCall,
    ServiceProcess,
    ServiceRun,
    SourceModule,
)
from bamboo.codemap.panda import deploy, processes, sql
from bamboo.codemap.panda.plugin import _DatabaseLeaves

# Pin s's templates (88de65c7), the lines that bear on a stop.
UNITS = {
    "panda.service.template": """\
[Unit]
Description=PanDA server httpd and daemon services
After=network.target remote-fs.target nss-lookup.target

[Service]
User=atlpan
Nice=0
Type=oneshot

# Pre check of DB schema version. Output can be seen running 'systemctl status panda.service'
ExecStartPre=/bin/sh -c '@@virtual_env_setup@@ && python -u @@install_purelib@@/pandaserver/test/SchemaChecker.py'

# Execute a dummy program
ExecStart=/bin/true
RemainAfterExit=yes
""",
    "panda_httpd.service.template": """\
[Unit]
Description=PanDA server httpd service
After=network.target remote-fs.target nss-lookup.target
PartOf=panda.service
After=panda.service

[Service]
User=atlpan
Type=notify
Nice=0
EnvironmentFile=/etc/sysconfig/panda_server_env
ExecStart=/bin/sh -c '@@virtual_env_setup@@ && /usr/sbin/httpd $OPTIONS -k start -D FOREGROUND'
KillMode=mixed
""",
    "panda_daemon.service.template": """\
[Unit]
Description=Panda server daemon
PartOf=panda.service
After=panda.service
After=network.target remote-fs.target nss-lookup.target

[Service]
User=atlpan
Nice=0
EnvironmentFile=/etc/sysconfig/panda_server_env
ExecStart=/bin/sh -c '@@virtual_env_setup@@ && \\
python -u @@install_purelib@@/pandaserver/daemons/master_systemd.py >> /var/log/panda/panda_daemon_stdout.log'
Restart=on-failure
""",
    "panda_mcp.service.template": """\
[Unit]
Description=Panda MCP service
PartOf=panda.service

[Service]
ExecStart=/bin/sh -c '@@virtual_env_setup@@ && python -u @@install_purelib@@/pandaserver/pandamcp/mcp_main.py'
""",
}
ENVIRONMENT = """\
# python venv
VIRTUAL_ENV=@@virtual_env@@

OPTIONS="-f @@virtual_env@@/etc/panda/panda_server-httpd.conf"
"""
CONF = """\
Include conf.modules.d/0*.conf
<IfModule mod_wsgi.c>
   WSGIPythonHome /opt/panda
   WSGIDaemonProcess pandasrv_daemon processes=${PANDA_SERVER_CONF_NUM_WSGI} home=/home/atlpan
   WSGIProcessGroup pandasrv_daemon
   WSGIApplicationGroup %{GLOBAL}
   WSGIScriptAliasMatch ^(/server/panda/.+)|(/api/.+)$ @@install_purelib@@/pandaserver/server/panda.py
</IfModule>
"""
# As tmaeno took them on aipanda099, 2026-12-04.
STANZA = """\
# THIS FILE IS AUTOMATICALLY DISTRIBUTED BY PUPPET.  ANY CHANGES WILL BE
# OVERWRITTEN.

/var/log/panda/*log {
  compress
  daily
  missingok
  notifempty
  rotate 120
  sharedscripts
  postrotate
     /usr/bin/systemctl stop panda.service > /var/log/panda/panda_server_log_rotate.log 2>&1 || true
     /usr/bin/systemctl start panda.service >> /var/log/panda/panda_server_log_rotate.log 2>&1 || true
     find /var/log/panda -name "panda-DBProxy.log*" -type f -mtime +30 -delete
  endscript
}
"""
HTTPD_TAKEN = """\
[Unit]
Description=PanDA server httpd service
After=network.target remote-fs.target nss-lookup.target
PartOf=panda.service
After=panda.service

[Service]
Type=notify
Nice=0
EnvironmentFile=/etc/sysconfig/panda_server_env
ExecStart=/bin/sh -c '. /opt/panda/bin/activate && /usr/sbin/httpd $OPTIONS -k start -D FOREGROUND'
KillMode=mixed
"""
FILES = [
    "pandaserver/server/panda.py",
    "pandaserver/daemons/master_systemd.py",
    "pandaserver/pandamcp/mcp_main.py",
    "pandaserver/test/SchemaChecker.py",
]


def _line(text: str, snippet: str) -> int:
    return next(number for number, line in enumerate(text.splitlines(), 1) if snippet in line)


def _root(tmp_path: Path) -> Path:
    root = tmp_path / "source"
    (root / "templates/systemd").mkdir(parents=True)
    (root / "templates/sysconfig").mkdir(parents=True)
    for name, text in UNITS.items():
        (root / "templates/systemd" / name).write_text(text)
    (root / "templates/sysconfig/panda_server_env.systemd.rpmnew.template").write_text(ENVIRONMENT)
    (root / "templates/sysconfig/panda_server.sysconfig.rpmnew.template").write_text('OPTIONS="-f other.conf"\n')
    (root / "templates/panda_server-httpd.conf.rpmnew.template").write_text(CONF)
    return root


def _modules() -> list[SourceModule]:
    return [SourceModule(package="x", rel_path=file, tree=None, source="", blob_sha="") for file in FILES]


def _deployment(tmp_path: Path, stanza: str = STANZA) -> deploy.Deployment:
    record = tmp_path / "record.json"
    record.write_text(
        json.dumps(
            {
                "values": [],
                "deployment": {
                    "taken": "by tmaeno on aipanda099",
                    "host": "aipanda099",
                    "date": "2026-12-04",
                    "files": {
                        "/etc/logrotate.d/panda_server": stanza,
                        "/etc/systemd/system/panda_httpd.service": HTTPD_TAKEN,
                    },
                    "enabled": ["panda.service", "panda_daemon.service", "panda_httpd.service"],
                },
            }
        )
    )
    found = deploy.read_deployment(record)
    assert found is not None
    return found


def test_a_unit_s_httpd_runs_the_scripts_its_conf_s_wsgi_daemons_run_and_a_python_unit_its_script(tmp_path):
    root = _root(tmp_path)

    found = {(one.unit, one.entry): one for one in deploy.service_processes(root, _modules(), None)}

    assert sorted(found) == [
        ("panda_daemon.service", "pandaserver/daemons/master_systemd.py"),
        ("panda_httpd.service", "pandaserver/server/panda.py"),
        ("panda_mcp.service", "pandaserver/pandamcp/mcp_main.py"),
    ]
    httpd = found[("panda_httpd.service", "pandaserver/server/panda.py")]
    assert (httpd.line, httpd.source, httpd.name, httpd.kill_mode) == (
        _line(UNITS["panda_httpd.service.template"], "ExecStart"),
        SOURCE_TEMPLATE,
        "httpd",
        "mixed",
    )
    assert httpd.through == [
        f"templates/sysconfig/panda_server_env.systemd.rpmnew.template:{_line(ENVIRONMENT, 'OPTIONS')}",
        f"templates/panda_server-httpd.conf.rpmnew.template:{_line(CONF, 'WSGIDaemonProcess')}",
        f"templates/panda_server-httpd.conf.rpmnew.template:{_line(CONF, 'WSGIScriptAliasMatch')}",
    ]
    assert httpd.premises[-1] == deploy.PREMISE_WSGI
    daemon = found[("panda_daemon.service", "pandaserver/daemons/master_systemd.py")]
    assert (daemon.line, daemon.name, daemon.kill_mode, daemon.through) == (
        _line(UNITS["panda_daemon.service.template"], "ExecStart"),
        "python",
        "control-group",
        [],
    )


def test_a_unit_s_process_is_the_service_whose_package_holds_its_entry(tmp_path):
    root = _root(tmp_path)
    (root / "templates/systemd/panda_jedi.service.template").write_text(
        "[Service]\nExecStart=/bin/sh -c '@@virtual_env_setup@@ && python -u "
        "@@install_purelib@@/pandajedi/jediorder/JediMaster.py >> /var/log/panda/panda_jedi_stdout.log'\n"
    )
    (root / "templates/systemd/panda_tool.service.template").write_text(
        "[Service]\nExecStart=/bin/sh -c 'python -u @@install_purelib@@/tools/tool.py'\n"
    )
    more = ["pandajedi/jediorder/JediMaster.py", "tools/tool.py"]
    modules = _modules() + [SourceModule(package="x", rel_path=one, tree=None, source="", blob_sha="") for one in more]

    found = {one.unit: (one.service, one.service_premises) for one in deploy.service_processes(root, modules, None)}

    def said(entry: str, package: str, service: str) -> list[str]:
        return [deploy.PREMISE_SERVICE.format(entry=entry, package=package, service=service)]

    assert found == {
        "panda_daemon.service": (
            SERVICE_SERVER,
            said("pandaserver/daemons/master_systemd.py", "pandaserver/", SERVICE_SERVER),
        ),
        "panda_httpd.service": (SERVICE_SERVER, said("pandaserver/server/panda.py", "pandaserver/", SERVICE_SERVER)),
        "panda_mcp.service": (SERVICE_SERVER, said("pandaserver/pandamcp/mcp_main.py", "pandaserver/", SERVICE_SERVER)),
        "panda_jedi.service": (SERVICE_JEDI, said("pandajedi/jediorder/JediMaster.py", "pandajedi/", SERVICE_JEDI)),
        "panda_tool.service": ("", []),
    }


def test_a_stop_in_the_host_s_postrotate_reaches_the_processes_of_the_units_part_of_the_unit_it_stops(tmp_path):
    root = _root(tmp_path)
    deployment = _deployment(tmp_path)
    processes = deploy.service_processes(root, _modules(), deployment)

    (rotation,) = deploy.log_rotations(root, deployment, processes)

    assert (rotation.file, rotation.line, rotation.source, rotation.logs, rotation.period) == (
        "/etc/logrotate.d/panda_server",
        _line(STANZA, "{"),
        SOURCE_TAKEN,
        ["/var/log/panda/*log"],
        "daily",
    )
    assert rotation.options == ["compress", "missingok", "notifempty", "rotate 120", "sharedscripts"]
    assert rotation.open == []
    (stop,) = rotation.stops
    # panda_mcp.service is PartOf panda.service too, but not enabled on the host.
    stopping = _line(STANZA, "systemctl stop")
    assert (stop.line, stop.units) == (stopping, ["panda.service", "panda_daemon.service", "panda_httpd.service"])
    daemon, httpd = stop.reaches
    assert (httpd.process, httpd.signal, httpd.via) == (
        f"panda_httpd.service:{_line(HTTPD_TAKEN, 'ExecStart')}",
        "SIGTERM",
        [
            f"/etc/logrotate.d/panda_server:{stopping}",
            f"/etc/systemd/system/panda_httpd.service:{_line(HTTPD_TAKEN, 'PartOf')}",
        ],
    )
    assert httpd.premises[:5] == [
        "/etc/logrotate.d/panda_server as taken on aipanda099, 2026-12-04",
        "/etc/systemd/system/panda_httpd.service as taken on aipanda099, 2026-12-04",
        "panda_httpd.service enabled on aipanda099",
        deploy.PREMISE_PART_OF,
        "systemd sends SIGTERM to the main process of panda_httpd.service, and SIGKILL to the rest at the stop's end",
    ]
    assert deploy.PREMISE_WSGI in httpd.premises
    daemon_unit = UNITS["panda_daemon.service.template"]
    assert daemon.process == f"panda_daemon.service:{_line(daemon_unit, 'ExecStart')}"
    assert daemon.via == [
        f"/etc/logrotate.d/panda_server:{stopping}",
        f"templates/systemd/panda_daemon.service.template:{_line(daemon_unit, 'PartOf')}",
    ]
    assert (
        "/etc/systemd/system/panda_daemon.service as the corpus template "
        "templates/systemd/panda_daemon.service.template writes it"
    ) in daemon.premises


def test_a_postrotate_line_not_read_as_a_stop_or_as_none_is_open(tmp_path):
    root = _root(tmp_path)
    stanza = STANZA.replace("  endscript", "     killall -u atlpan python\n  endscript")
    deployment = _deployment(tmp_path, stanza)

    (rotation,) = deploy.log_rotations(root, deployment, deploy.service_processes(root, _modules(), deployment))

    assert rotation.open == [f"{_line(stanza, 'killall')} killall -u atlpan python"]
    assert deploy.log_rotations(root, None, []) == []


def test_a_wsgi_alias_runs_in_httpd_whether_or_not_the_conf_names_its_daemon_group(tmp_path):
    """Where the group line follows the alias, the script still runs in the group's daemon processes; with no group,
    in httpd's own: the stop ends either.  With two groups, which one runs it is not read."""
    httpd = ("panda_httpd.service", "pandaserver/server/panda.py")
    conf_file = "templates/panda_server-httpd.conf.rpmnew.template"
    group = "   WSGIProcessGroup pandasrv_daemon\n"
    after = CONF.replace(group, "").replace("</IfModule>\n", group + "</IfModule>\n")
    two = CONF.replace(group, group + "   WSGIProcessGroup other\n")
    variants = [(after, [f"{conf_file}:{_line(after, 'WSGIDaemonProcess')}"]), (CONF.replace(group, ""), []), (two, [])]
    for index, (text, daemon) in enumerate(variants):
        root = _root(tmp_path / str(index))
        (root / conf_file).write_text(text)

        found = {(one.unit, one.entry): one for one in deploy.service_processes(root, _modules(), None)}

        assert found[httpd].through[1:] == [*daemon, f"{conf_file}:{_line(text, 'WSGIScriptAliasMatch')}"]
        assert found[httpd].premises[-1] == deploy.PREMISE_WSGI


# The services running a way's entry: the server's routing runs an endpoint in panda.py's process; JediMaster.py's
# process starts the knights.
SERVED = {
    "pandaserver/server/panda.py": """\
from pandaserver.api.v1 import task_api


def application(environ, start_response):
    return task_api.resume(environ)
""",
    "pandaserver/api/v1/task_api.py": """\
import threading


def resume(req):
    threading.Thread(target=send, args=(req,)).start()
    return send(req)


def send(name):
    return name
""",
    "pandajedi/jediorder/JediMaster.py": """\
import multiprocessing

from pandaserver.api.v1 import task_api


class JediMaster:
    def launcher(self, name):
        task_api.send(name)

    def start(self):
        proc = multiprocessing.Process(target=self.launcher, args=("x",))
        proc.start()


if __name__ == "__main__":
    master = JediMaster()
    master.start()
""",
    "pandaserver/daemons/lonely.py": """\
import threading


def tick():
    pass


def lonely():
    threading.Thread(target=tick).start()
""",
}


def test_an_endpoint_runs_in_the_server_s_service_and_a_start_in_its_starter_s_unit(tmp_path):
    """An endpoint and a start its function makes run in the server's process; a knight's start in JediMaster.py's,
    whose request sent to the endpoint runs in the server's, not the knight's; a thread no unit reaches has none."""
    roots = {}
    for rel, text in SERVED.items():
        path = tmp_path / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        package = rel.split("/")[0]
        roots[package] = tmp_path / package
        for parent in path.relative_to(tmp_path / package).parents:
            (tmp_path / package / parent / "__init__.py").touch()
    calls = calls_mod.Calls(calls_mod.Types(roots, {}))
    modules = [
        SourceModule(package=rel.split("/")[0], rel_path=rel, tree=calls.types.tree(rel), source=text, blob_sha="")
        for rel, text in SERVED.items()
    ]
    httpd = ServiceProcess(
        unit="panda_httpd.service",
        line=11,
        source=SOURCE_TAKEN,
        entry="pandaserver/server/panda.py",
        name="httpd",
        premises=[deploy.PREMISE_WSGI],
    )
    jedi = ServiceProcess(
        unit="panda_jedi.service",
        line=15,
        source=SOURCE_TEMPLATE,
        template="templates/systemd/panda_jedi.service.template",
        entry="pandajedi/jediorder/JediMaster.py",
        name="python",
    )
    deployment = deploy.Deployment("by tmaeno", "aipanda099", "2026-12-04", {}, ["panda_httpd.service"])
    with sql.across_calls(calls):
        fragment = MapFragment(
            map_id="m",
            derived_from="v",
            reach_graph=reach.graph(calls, "m", "v", _DatabaseLeaves()),
            service_processes=[httpd, jedi],
            endpoints=[Endpoint(route="task/resume", version="v1", function="pandaserver/api/v1/task_api.py::resume")],
            process_starts=processes.process_starts(calls, modules),
        )
        # The knight's client sends the API a request (as Client.reassign_jobs does job_api.reassign): the handler runs
        # in the server's process, not the knight's.
        (launcher,) = [node for node in fragment.reach_graph if node.owner.endswith("JediMaster.launcher")]
        launcher.calls.append(
            ReachCall(line=1, callee="resume", to="pandaserver/api/v1/task_api.py::resume", how=reach.HOW_SENT)
        )
        record = reach.ReachGraph(fragment.reach_graph)

        given = deploy.attach_services(fragment, calls, record, deployment)

    (endpoint,) = fragment.endpoints
    assert endpoint.services == [
        ServiceRun(
            process="panda_httpd.service:11",
            entry="pandaserver/server/panda.py",
            rule=SERVICE_ROUTED,
            premises=[
                "/etc/systemd/system/panda_httpd.service as taken on aipanda099, 2026-12-04",
                "panda_httpd.service enabled on aipanda099",
                deploy.PREMISE_WSGI,
                deploy.PREMISE_ROUTED.format(entry="pandaserver/server/panda.py"),
            ],
        )
    ]
    starts = {start.owner: start for start in fragment.process_starts}
    knight_start = "pandajedi/jediorder/JediMaster.py::JediMaster.start"
    resume_start = "pandaserver/api/v1/task_api.py::resume"
    assert sorted(starts) == [knight_start, resume_start, "pandaserver/daemons/lonely.py::lonely"]
    # The endpoint's thread runs in the server's process alone.
    (served,) = starts[resume_start].services
    assert (served.process, served.rule) == ("panda_httpd.service:11", SERVICE_STARTED_IN)
    assert served.premises[-1] == (
        f"{deploy.PREMISE_ROUTED.format(entry='pandaserver/server/panda.py')}; {deploy.PREMISE_STARTED_IN}"
    )
    knight = starts[knight_start]
    assert [(one.process, one.rule) for one in knight.services] == [("panda_jedi.service:15", SERVICE_STARTED_IN)]
    assert knight.services[0].premises == [
        "/etc/systemd/system/panda_jedi.service as the corpus template "
        "templates/systemd/panda_jedi.service.template writes it",
        "panda_jedi.service not enabled on aipanda099: the record does not say which machines run it",
        deploy.PREMISE_STARTED_IN,
    ]
    assert starts["pandaserver/daemons/lonely.py::lonely"].services == []
    assert given == 3
