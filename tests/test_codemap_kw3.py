"""KW-3 (a): an earlier write's arm read once per key of the constant mapping its turn reads an item of
(WriteArm.keyed_by / keys)."""

#: KW-3: pin s's JediTaskSpec.commandStatusMap (JediTaskSpec 855-868) whole, set into the getTasksToExecCommand_JEDI
#: fixture's JediTaskSpec.
KW3_SPEC_OLD = 'class JediTaskSpec:\n    _attributes = ("jediTaskID", "status")\n'
KW3_SPEC_NEW = '''class JediTaskSpec:
    _attributes = ("jediTaskID", "status")

    @classmethod
    def commandStatusMap(cls) -> dict[str, dict[str, str]]:
        return {
            "kill": {"doing": "aborting", "done": "toabort"},
            "finish": {"doing": "finishing", "done": "passed"},
            "retry": {"doing": "toretry", "done": "ready"},
            "incexec": {"doing": "toincexec", "done": "rerefine"},
            "reassign": {"doing": "toreassign", "done": "reassigning"},
            "pause": {"doing": "paused", "done": "dummy"},
            "resume": {"doing": "dummy", "done": "dummy"},
            "avalanche": {"doing": "dummy", "done": "dummy"},
            "release": {"doing": "dummy", "done": "dummy"},
            "break": {"doing": "tobroken", "done": "breaking"},
        }

    @classmethod
    def internal_commands(cls) -> list[str]:
        return ["break"]
'''

KW3_ARMS = [
    'newTaskStatus = "running"',
    "# KW_ARM",
    'newTaskStatus = "scouting"',
    'newTaskStatus = "staged"',
    'newTaskStatus = commandStatusMap[commandStr]["doing"]',
    'sqlTU += "SET status=oldStatus,"',
]


def _kw3_arms(tmp_path, monkeypatch, old=KW3_SPEC_OLD, new=KW3_SPEC_NEW):
    from tests.test_codemap_lane2 import _kw_at, _kw_commands

    fragment, commands = _kw_commands(tmp_path, monkeypatch, old=old, new=new, arms=KW3_ARMS)
    put = _kw_at(commands, 'retTaskIDs[jediTaskID] = {"command": commandStr, "comment": comComment, "oldStatus": taskStatus}')
    (record,) = [one for one in fragment.put_writes if one.line == put]
    return {arm.line: arm for arm in record.earlier[0].arms}, commands


def test_an_arm_read_per_key_of_the_mapping_its_turn_reads_says_the_keys_reaching_the_put(tmp_path, monkeypatch):
    """KW-3 (a): getTasksToExecCommand_JEDI binds newTaskStatus from commandStatusMap[commandStr]["doing"] at 4446.
    Read once per command: 4446 reaches the put by kill, finish, retry, incexec, reassign and break -- pause and
    resume are shut at 4528, avalanche takes 4440's branch first, release sets update_task = False before the UPDATE;
    4469's ``SET status=oldStatus`` (newTaskStatus 'dummy') by none.  The arms the flags shut are not read per key."""
    from tests.test_codemap_lane2 import _kw_at

    arms, commands = _kw3_arms(tmp_path, monkeypatch)
    item, dummy = _kw_at(commands, KW3_ARMS[4]), _kw_at(commands, KW3_ARMS[5])
    assert (arms[item].reaches, arms[item].keyed_by, arms[item].keys) == (
        True,
        "commandStr",
        ["kill", "finish", "retry", "incexec", "reassign", "break"],
    )
    assert (arms[dummy].reaches, arms[dummy].keyed_by, arms[dummy].keys) == (True, "commandStr", [])
    for snippet in KW3_ARMS[:4]:
        arm = arms[_kw_at(commands, snippet)]
        assert (arm.reaches, arm.keyed_by, arm.keys) == (False, "", [])


def test_a_mapping_the_map_cannot_read_leaves_the_arms_unkeyed(tmp_path, monkeypatch):
    """Where the function the mapping comes from is not in the corpus's rows -- the fixture's JediTaskSpec without
    commandStatusMap -- no arm is read per key, and *reaches* stands alone."""
    from tests.test_codemap_lane2 import _kw_at

    arms, commands = _kw3_arms(tmp_path, monkeypatch, old="", new="")
    for snippet in KW3_ARMS:
        assert (arms[_kw_at(commands, snippet)].keyed_by, arms[_kw_at(commands, snippet)].keys) == ("", [])


#: KW-3: a turn that binds the item's name before reading it off the mapping -- the arm's own binding, not the value
#: the turn came to it with, is what the tests after it read.
KW3_OWN = r'''
from pkg.proxy import DBProxy


class JediTaskSpec:
    @classmethod
    def commandStatusMap(cls):
        return {"kill": {"doing": "aborting"}, "pause": {"doing": "none"}}


class Commands(DBProxy):
    def getTasksToSet_JEDI(self):
        retTaskIDs = {}
        statusMap = JediTaskSpec.commandStatusMap()
        self.cur.execute("SELECT jediTaskID,commandStr FROM ATLAS_PANDA.JEDI_Tasks", {})
        resList = self.cur.fetchall()
        for jediTaskID, commandStr in resList:
            newStatus = "none"
            newStatus = statusMap[commandStr]["doing"]  # KW3_OWN_ARM
            varMap = {":jediTaskID": jediTaskID, ":status": newStatus}
            self.cur.execute("UPDATE ATLAS_PANDA.JEDI_Tasks SET status=:status WHERE jediTaskID=:jediTaskID", varMap)
            if newStatus != "none":
                retTaskIDs[jediTaskID] = commandStr
        return retTaskIDs
'''


def test_an_arm_binding_the_item_s_name_is_read_with_its_own_value(tmp_path, monkeypatch):
    """The turn comes to the arm with ``newStatus = "none"``; the arm binds it to the command's item, so kill
    (``"aborting"``) reaches the put under ``if newStatus != "none":`` and pause (``"none"``) does not."""
    from bamboo.codemap.models import KeyFrom
    from tests.test_codemap_lane2 import _kw_at, _kw_build

    arm = _kw_at(KW3_OWN, "# KW3_OWN_ARM")
    update = _kw_at(KW3_OWN, 'self.cur.execute("UPDATE')
    froms = [
        KeyFrom(
            owner="pkg/commands.py::getTasksToSet_JEDI",
            statement=update,
            table="JEDI_Tasks",
            term="jediTaskID=:jediTaskID",
            writes={"JediTaskSpec.status": [arm]},
        )
    ]
    junction = [("commands", "Commands.getTasksToSet_JEDI", "KW3_OWN_ARM", "JediTaskSpec.status")]
    fragment = _kw_build(tmp_path, monkeypatch, froms, arms=junction, commands=KW3_OWN)
    (record,) = [one for one in fragment.put_writes if one.line == _kw_at(KW3_OWN, "retTaskIDs[jediTaskID] = commandStr")]
    (written,) = record.earlier
    assert [(one.line, one.reaches, one.keyed_by, one.keys) for one in written.arms] == [(arm, True, "commandStr", ["kill"])]
