# The querier: known issues

Where the querier is known to fall short, how each shortfall shows in its output, why it is not fixed
now, and what should bring it back.  Each item names the code it is about, and that code points back
here as `KNOWN_ISSUES.md K<n>`.  An item comes off this list in the commit that fixes it, with its
pointers; ids are not reused.

**Shows** says what a reader of a run's output sees: *a stop* -- the run stops and says why (the safe
way); *said* -- the output says it, and the run goes on; *silent* -- nothing in the output marks it.
**This list is not a census: an issue missing from it is not evidence that the querier is right.**

## S5 -- what the call returned (`rerun.Rerun.rows`)

### K1. Reading 2 holds for one class of call only

It counts the jobs not yet final at each pass, from the job status histories, and takes those to be
what the call returned.  So it assumes:

- the rows are jobs (PandaID, `job_statuslog`, `job_rows`);
- PanDA's table life, written in `rerun.py` and not taken from the map: a job sits in `ACTIVE_TABLES`
  until it reaches one of `FINAL_STATES`;
- the call's WHERE is its key alone.  A call that also filters on the status, such as
  `getQueuedPandaIDsWithTask_JEDI` (`jobStatus NOT IN (...)`), is counted as if it did not;
- the pass printed `len(<name>)`, and the arm waits for that list to empty (the END's criterion 4).

*Shows:* a stop -- where the call reads a table outside `ACTIVE_TABLES`, where reading 2's count
differs from a printed one, or where the counts break the assumption at their moment
(`at_one_moment`).
*Why not now:* the cases that reach S5 all call one method (`getPandaIDsWithTask_JEDI(jediTaskID,
True)` in TaskCommando); a general rule shaped on them would fit them only.
*Revisit:* build order 2 (tmaeno, 2026-10-15: no longer "when other calls reach S5"), with the evaluator L2 and S1
read statements by (`_true_spans`).  First count, from the map, the calls an S4 stop at the database
can name, by class (the tables, the kinds of condition, whether the method returns the rows it
fetched).  The general form would be parts: the map's tables and conditions of the call; the rows at a
time, per row kind, from its status history and the tables it moves through; the conditions evaluated
on those rows.  Reading 2 is that with job rows and no condition but the key.

*Changed (2026-11-19, the harness's switch from db_read to task/get_job_rows, upstream 31f1a14a, delegated design):*
the endpoint's counts and job rows name no table, and a job the same in two tables is one row.  Such a row is placed
by its jobStatus, as the rows file's source says (`tables_by_status`, `placed_in`: a final job in jobsArchived4 or the
archive, any other in jobsDefined4 or jobsActive4).  Reading 2's assumption is then that word, not read at the counts'
moment, and the output says so.  A call that reads only one of the two tables a job not yet final may be in stops
(`at_one_moment`'s fourth part, "the counts to place every job").  The endpoint's counts are its first page's moment
and its rows every page's, as of the last: rows naming no table are needed read at or after the counts' moment, not at
it, and the rows-to-counts check that follows stays.  Rows a db_read file names tables for are read as before.

*Changed (P115, 2026-11-24, the harness's rr6 rows-r1 of MT-aborting-late, delegated design):* the harness lays a
task's jobs in the rows file's collection form too -- the `linked` JobSpec rows reached from the task's key, each naming
its table, and `statuslogs`' JobSpec states by PandaID -- and S5 read `job_rows` / `job_statuslog` only: a rows file
holding the jobs that way stopped as if it had none (rows-r1 changed no line of MT-aborting-late).  `task_jobs` reads
that form as task/get_job_rows' (the columns in lower case, `table` as `tbl`, `t_final` the time of the first final
state in the job's history, as the endpoint gives it); a file with `job_rows` is read as before.  The entry's
`not_read` -- a table whose rows of the key are cut at a cap -- is a stop: reading 2 would set part of the key's jobs
against the printed counts.  Its rows ask names what readings 2 and 4 read: every job of the key not final at the
first pass (`not_final_before`), with its history.  Measured (x48, rr6's rows-r1): MT-aborting-late stops on the cut and asks
the jobs not final at its first pass; NT-finishing-late, MT-finishing-late and NT-aborting-late (job_rows) keep every
line.

### K2. S5's premise is not checked

The premise: the count a pass printed is the number of rows the statement returned by the key.  A
facade may return something else: `peekJobs` returns one entry per job ID asked, found or not.

*Shows:* a stop where it has been seen (`peekJobs` reads tables outside `ACTIVE_TABLES`); latent
elsewhere.
*Revisit:* with K1; whether a method returns the rows it fetched is the map's to read.

### K4. Through the file door, S2 reads the passes after the statuslog's `as_of`

It drops them only where the door needs a window (`Rerun.passes`).  Reading 2 at such a pass takes
each job's last state before the histories' `as_of`.

*Shows:* mostly a stop at the fit (a job that moved after `as_of` makes the counts differ); silent only
where such moves cancel out.  The END of a wait still open needs the statuslog and the counts read after
the last pass.
*Revisit:* drop those passes through either door, or need each pass before the histories' `as_of`.

## Windows (`windows.py`)

### K5. `STUCK_SPAN` (6 h) is an account, not a measurement

A mover retries every few hours (tmaeno, 2026-10-13), so S1 asks a stuck window's last 6 h first.  Since build order
2a it sizes only that first ask: a mover with no run of its own there is asked over the rest of the window
(`windows.rest`), so one that retries less often costs a second round of asks rather than going unseen.

*Shows:* the line "no run of its own from ...: asking the rest of the window" and the rest's window.
*Revisit:* when the second round's asks cost too much; measure the movers' retry gaps.

### K6. H6 finds a maker only in a run that holds one of the job's rows

H6 asks the make calls' logs at each of the job's statuslog rows, at the row's second on its host
(`windows.rows_until`), and takes a run there that printed the name at a make call and names the job.  A maker that
wrote no row of the job -- a run that made the object before the job was created, and wrote none of its rows -- is
not seen.  The window was the Datasets row's `creationdate` before; that row is of the first run to use the vuid
(insertDataset writes none where one is), not of this job's, and gave JEDI's make calls no window at all.  The door
over files knows no file's machine: a run in any file given that holds the row's second is taken, and the row's
line says "in the files given, their machine not known", not the row's host.

*Shows:* a stop at H6, "a make call whose function printed the object's name, in a run holding one of the job's
rows and naming the job", and the line of each row asked.
*Revisit:* when a case's maker wrote no row of its job.

## The record door (`recorded.py`)

### K7. `EDGE` (10 min) is the windows' slack, not a measured gap

A run whose records stop for longer than `EDGE` across a log rotation is read as whole while it is not.

*Shows:* silent (the module docstring says it; a run's output does not).
*Revisit:* measure, per log, the longest gap between the records of one run, e.g. the passes of a
task's mark.

### K8. Every machine that lists the log's name is asked

`Ask.service` is always `"unsettled"`: the rule that would name a log's service by its entry process is
not built.

*Shows:* nothing wrong; it costs asks on machines that cannot hold the run.
*Revisit:* when the asks' cost matters.

### K9. JEDI's log clocks were measured against the database on some of its machines only

*Shows:* said (a note on every log read from JEDI's machines).

### K13. The round that asks a run's mark reaches only the key's records near the window

The records are not cut to the window (a widened ask reuses them, and a rotated file's record holds the key's lines of
its whole day), so the key's records include runs of other hours.  Since 2026-11-04 `RecordedLogs._read` asks the mark
that does not hold the key only of a key record within `EDGE` of the window.  Before, it asked every such mark, over
the window: in the analyzer handover's six sets 25 of the round's 65 asks named a mark with no line of the key in the
window +- 10 min -- 15 runs after it (periodic marks: getTasksToBeProcessed_JEDI 7, getTasksToExecCommand_JEDI 4), 7 on
both sides and none in it, 3 before (insertNewJob's marks at the job's creation, 7 min to 11.6 h before a stuck
window) -- and of the harness's round 20 most were AtlasProdWatchDog's stamps and setCloudToTasks_JEDI's mark 4-8 h
after MT-staged-late's window (out/l2bk/mark_round_windows.py).  None was a run that named the key before the window's
slack and went on into it.
*Shows:* such a run -- one that names the key at its start, more than `EDGE` before the window, and writes the row
inside it -- is not asked: the window holds its key-less lines only, and they are read as no run of the key.  Such a
mark's run is the key's records alone; since 2026-11-05 it is read as cut, as a run is judged whole by what was searched
for the strings that return its records (`Log.whole` takes the mark), and nothing searched for the mark's.  Before, it
was judged by what was searched for any string, and with no entry row among its records a candidate's pass spanned from
a key record before the window to one after it: in m-cut2's MT-defined-late, reactivatePendingTasks_JEDI:4704 was kept
at 12:30:50 on its records at 11:29, 13:06 and 13:17, where the whole mark showed none of its 133 passes there.  That
arm is no candidate: its UPDATE requires status 'pending' (the map's `row_precondition`), and the row before held
'defined'.  H2 does not read the precondition; S1 and L2 do (`arms_of`).
*Revisit:* measure, per log, how long a mark's run goes on past its last record of the key; the functions whose pass
prints the key that far before its write are the map's to name (below).
For S1 (and S2 after it) the round is narrower (`recorded._partial`, 2026-10-26): S1 names the functions whose runs it
reads, and a DB proxy method's mark of none of them is not asked, nor one of theirs whose key records come in
pieces `EDGE` or more apart -- a mark the method's calls share (`getTasksToExecCommand_JEDI < vo=None label=None >`),
whose run is every call in the window: G's round asked 492 marks, 9 of them a writer's, and that one was cut at
1 MB in all 18 files (bamboo-e1).  Such a mark's key records are read as a run cut at both ends (`Log.partial`: rule
8 reads no row missing from it), so a mover whose run it is is followed on positive evidence only.  A shared mark
seen in one piece is still asked, and comes back cut.
A mark of theirs whose rows below WARNING all start with fixed text (`rows.mark_heads`) is asked for those rows and
every line at WARNING and above (`recorded._narrowed`, 2026-10-31; the harness's to-querier-63): a call of
getTasksToBeProcessed_JEDI was 382,661 lines in MT-ready-stuck's round 5, 381,600 of them its callee's, one per task
listed, and a second of them stopped the recorder's paging.  A run of such a mark holds no other function's line below
WARNING, and rule 8 and E6 read such a row as not searched (`Run.holds`; said on the run's line).  A message the
shapes read as a leading hole (an f-string's expression, a conditional) leaves the mark asked whole: insertNewJob's
rows start with `job.PandaID`.  A narrowed ask is not read from a record of the whole mark cut at 1 MB over its window
(`recorded._settled`): its strings hold the cut one and more, read fewer lines a second, and may pass where it stopped,
so it is asked anew -- where the record says what was read for each cut string (fieldtest ca43fb9's `read`), only if a
string the ask needs is cut, and an ask that drops the string that filled the stopped second is read from it whole
(`recorded._read_for`).  An ask of the cut string itself is not asked inside its record's window +- `EDGE` (2026-11-05):
the recording step reads a cut string on from where it stopped there (`--again`), or cannot -- MT-ready-stuck's and
Tr's getTasksToBeProcessed_JEDI marks, cut at the second of their own call in a rotated file, 10 asks the harness found
no round could fill (to-querier-120) -- and the part left is a hole of the mark's run.  H2 and F1 name their
candidates to the door as S1 does (2026-11-02): they judge a candidate on its passes alone, and a run whose mark names
another method is none of them (`which_ran.passes_at`, `of_mover`, K47), so a mark of a method that is no candidate is
not asked.  Before, they asked every mark whole, for a writer handed its caller's logger, whose rows under the caller's
mark no judge read: 6 of the harness's round 16's 7 asks were `push_job_status_message < ... >`, a mark of no
candidate, whose run is one line already held, each a grep of a whole DBProxy log of 3.0-3.2 GB, 3 of them timed out
(to-querier-107).  A candidate's mark they still ask whole (`Logs.log`'s *whole*): neither read as cut for the calls
sharing it nor asked for its own rows alone, which S1 needs over a stay's hours.  At a row's moment a shared mark's run
is one call, and read as cut it lost the must rows MT-exhausted-late's choice of getTasksToExecCommand_JEDI:4442 was
shown by (13 records at 11:14:22-23, whole in the record); counting only its pieces near the window instead asked the
mark over hours once the run was widened, and S1 then asked getTasksToBeProcessed_JEDI's marks over a stuck window's 6
hours (both measured, the analyzer handover's out/k13).  A candidate's rows under a caller's method mark (a logger
handed in) are read by neither H2 nor S1; how many such rows the map holds is not counted yet.
A run near an end of what was searched widens the window past it once, and the end is one the asks over the window
itself searched (`recorded._runs`'s *own*, 2026-11-03).  Before, it was any record at hand: a mark asked for a row's
moment was answered from the record of the round before's widened ask (`_within` prefers the machine's record), and a
periodic method's mark (`rescueUnLockedTasksWithPicked_JEDI < vo=atlas label=user >`, a pass every few minutes) is one
run as far as any record reaches, so each round asked it EDGE further back: MR-T-53351604-rescueTime's 081 went 13:09:14,
12:59:13, 12:49:12, 12:39:11 in rounds 5-18, and round 6 took three machines to their files' starts (the harness's
round 18).  A run reaching past the window's own search is read as cut there.  So is one reaching past the search of
an ask answered from other asks' records (`recorded._held`, 2026-11-05): those records are not the window's own -- a
widened ask's record among them would widen again each round -- while a new ask's record would be, and widen once.
The answer needs every second of the ask's window searched, not EDGE past it.  Since 2026-11-04 only a run whose mark
holds the key is widened.  A mark that does not hold the key is shared: a periodic method's, the setupper's stamp,
or the first word of a line with no mark, which the records read as its mark (ContentsFeeder's "failed to get taskSpec
for jediTaskID=..." -> `failed`).  Its run is read as cut at that end, and the log's notes say how many.  The pass that
decides sits within a second of its row: MT-toretry-late's 19:19:29.607 to .611, rescueTime's 082 13:09:13.450 to
13:09:14.128 (the harness), and superStatus's hour of prepareTasksToBeFinished_JEDI decided nothing.
*Revisit:* a function whose pass prints the key only farther before its write than EDGE.  Its window then holds only
key-less lines of the run, and widening is what ties the run to the key.  The map is to say which functions do this,
from their prints and the write (asked by the harness, 2026-11-04); the door does not read it yet.  And a run near an
end of what other asks' records searched, read as cut where a new ask's record would have widened past it: count them
on the measured sets before deciding whether such an answer should widen from the files meeting the window alone.

### K40. A truncated file with no `searched` is read up to its last record, whichever string's

A file is `truncated` where any string of its ask was cut at 1 MB, while the ask's other strings ran on to the file's
end; read up to its last record returned, it counts as searched the stretch past a cut string's last record, where
that string's records were never fetched (and the cut record's second).  On pin m's records (the harness, 10-30 20:4x):
157 of 315 truncated entries end on a record after a cut string's last, 99 of those over the ask's window --
MR-T-53354737-queuedTime reads aipanda081's panda-JediDBProxy.log-20261029.gz as searched at 10-29 07:43:04, though
`getTasksToRefine_JEDI < vo=None label=managed >` was cut at 10-28 07:52:08.  A record saying where every string was
read (`searched`) is read only there, and a later round writes such records again with `replaces` (tmaeno: "OK", 10-30
20:5x).  Such a record answers no ask but one of its own strings from 2026-11-05 (`recorded._settled`): another ask is
asked anew rather than read past the cut.
*Shows:* silent: the "not searched" lines of H2 and S2 leave the machine out, and a log read as searched whole with no
run of the key there reads as no writer's pass.
*Revisit:* when the harness's round rewrites every truncated entry with `searched`; the records snapshots taken
before it keep the overread.

## The rows ask (`Rerun.ask_rows`)

### K36. Rows the rows file does not have are asked, and nothing of the querier's answers them

Where a step stops for rows the rows file does not have, it says them as an ask a fetch can answer, written to
`--rows-asks` (none unless given), each once, `{"rows": {...}, "step", "why"}` (the harness's rows ask, stage 1,
10-29).  Four places ask: a walk's loop over a row's collection the file lacks (`Walk.elements`: `collection`, the
row by its class and the key the dump's tables name its identity by, and the attribute; the element's class is
`null`, not known here), S5's call whose rows, history or counts the file lacks (`statement`: the proxy's statements
the call runs as `<file>:<line>`, the tables it reads, each argument's value in each pass -- `"unknown"` where the
run's is not known -- and the passes' times), L3's answers the file lacks (`sql`: the question's name, its SQL and
its structure, `question` (`parts.asked`): the part, the moment or the window, the terms read then and those read
now, the columns grouped by, the key and how it ranks, the columns an answer holds -- and no `db_read` form, both
being windows over the history: K48), and a statement S1 or L2 compares with a class the file has no row of (`Rerun.ask_linked`,
the 4th place, the harness's to-querier-57: `collection` with the attribute `null` and the class named, `where`,
the class's columns the statement's joins compare with the row's, with the row's values -- the task's datasets by
jediTaskID -- and `via`, each pair by name as the rows file's `linked` names one (`from` the row's class, `to` the
class asked); one per pair of sources the joins meet by).  The 4th place does not stop: the statement stays `not
settled`, as before.  It asks only where the rows could change the verdict (not for a statement `refused`), and
not for a class joined to the row only through another table, a class-less table (`T_TASK`: its join side names
no attribute) or a join column the row does not hold.  Nor does it ask rows the file's `linked` holds by one of
those pairs for the row's value (a job's files, `JobSpec.PandaID -> FileSpec.PandaID`): S1 reads one row per class
(`rows`), not `linked` or `files`, so its "no row of FileSpec" means none in `rows`; it says the file holds them,
which no step compares yet.  On the harness's stuck cases of 10-29 (runs/20261029-150512-m-r1)
its 51 not-settled judgements lacking rows (JediDatasetSpec 50, FileSpec 1) all join the row directly
(`out/nrow/nr0-summary.txt`); JediFileSpec and T_TASK appear there only in refused ones; the FileSpec one's rows
are in its file's `linked` (the harness's reading of f99a537's ask, 10-29).  The fetch that answers
them is the harness's (stage 2); until it reads them the file keeps its sections as now.  A stop no other rule
names, with rows asked at one of the first three places, has the code `rows` -- not `asks`, which the harness records
the logs for (`Rerun.rows_code`).  Each ask carries its place (`place`: `loop`, `call`, `answers`, `linked`).  The 4th
place's asks alone do not code a stop: its statement stays not settled whatever the rows, so a stop beside them is not
one for them (NT-pending-late, r4x38, was coded `rows` though its stop is two U2 branches, K55 and a log ask; tmaeno's
OK 2026-11-15 18:34).  The first place need not stop either: a loop over a collection the file lacks leaves what it
binds unknown (`Walk.elements` gives None) and the walk goes on, so a stop after it for another reason is coded `rows`
all the same; none on v88's r5 (its only rows asks are the 4th place's, 2 questions).  An iterable the walk does not
read as a row's attribute asks nothing.

*Shows:* `rows_asks` in result.json (`path`, `count`); each ask's `place` in the rows-asks file; a stop coded `rows`.
*Revisit:* when the harness's fetch answers them (stage 2); when the rows file's old sections go (stage 3).  The 4th
place's answer is many rows of a class (a task's datasets), and S1 compares one row of each class: reading it needs
a comparison that takes the row where some joined row holds the terms, which is not built.

*Changed (the harness's linked entry, 2026-11-22):* the harness lays a collection ask's answer as one `linked`
entry, every table's rows, each row with its `table`, and `not_read` naming each table it could not read and why
(fieldtest 455447e; `filesTable_ARCH` has no index on `dataset`, so a FileSpec ask by dataset is refused there).
Such an entry's rows are the read tables' only.  The readers that count rows or say none read it so: P58's count is
a bound (at least, where the rows not read can only add) and says not the observed value only past it; H's terms
and O1's count over linked rows read a class with a table not read as no rows linked (the last row to move, or a
row not moved, may be in it), said with the tables; P14's producer says none of the rows read, with the tables;
a 4th-place ask holding such an entry says the tables.  The readers that only name a class or take values from
the rows (`_element_rows`, `_linked_marks`) are unchanged.

## S1, S2 -- the movers of a stuck value (`Rerun.stuck`, `Rerun.passes`)

### K14. A mover that writes through what it calls is not followed

S1 counts a mover's arms in its own function only; `TaskBuffer.killJobs` writes through the proxy's
`killJob`, `archiveJob` and `retryJob`, and counts none.

- Such a mover that ran stops at S2: S2 and S3 judge the mover's own arms, and read none of what it calls.
- S1 asks the map's reach of each mover with no arm of its own (`Rerun._reach_of`, `reach_said`): from the def holding
  its statement -- every def of its name where it takes rows another selects -- does any function it can go on into
  hold an arm moving the value off?  It drops the mover (`reaches-no-write`) only where the answer is `[]`: no write
  reached and no call on the way left open.  The reach closes a call left open where no function of the corpus of
  its name can lead to a write (`closed_by_name`, the map's O1); a drop that rests on that names the calls closed.  It keeps one whose own defs hold an arm the junctions place there though
  S1 counts none, and one where the map could not read where all its rows go (a gap that may hide a write the reach has
  no junction for: any `ReaderGap` but a statement read only in part, whose gap is which rows it takes -- `hides_where`).
  Every gap is said, a part-read one too (`map-gap`, in the map's words).  A kept
  mover says why as before (`kept_without_arms`) and what the reach found: the writers reached, or the calls left open.
  A dump with no `reach_graph` keeps them all, and says so once.
- Kept for a call left open is not "can move it": the answer is `None`, not a write.
- A mover whose statements' rows reach none of its arms is asked so too, those arms left out of where the reach ends
  (K28); where it writes nothing so, it is a writer that takes a row by its key (K16).

*Shows:* a stop at S2 for a mover that writes through its calls; each kept mover's reasons and reach in S1's output; a
dropped one's line, and its `reach` in result.json.
*Revisit:* following a mover's calls to their arms (S2 per callee).  The map closing holes (its precision items after
reach v1) moves movers from kept to dropped with no change here.

*Changed (L2's movers, 2026-11-21, tmaeno's question on NJ-starting-late, delegated design):* L2 asks the same reach of
a mover with no arm of its own whose statements do not all refuse the row (`Rerun._movers_in_window`; one refused by
them stays `refused`): `reach_said`'s drop is its verdict `reaches no write`, out of "not ruled out"; a kept one says
the reach's line beside K14's.  On lkwm's 39 cases it dropped 31 functions' entries in 30 cases, each read on its pin:
readers (peekJob, getTaskWithID_JEDI), writers of other columns (superStatus, useJumbo, frozenTime, files' status,
DEFT's table), getTasksToBeFinished_JEDI (scouted to running only), and retryJob, whose in-place UPDATE at 4162 no
placed caller runs (K30: every route hands getNewPandaID True), so its 4032 makes a new row.  NJ-starting-late: copyArchive's selections at 309,
472 and 1172 hand their rows to Watcher.run, whose first call is peekJobs -- L2 named peekJob a mover and left it
undecided, though it only reads (closure 20, nothing open); the writer on that way, Watcher.run's arm 117, is a mover
of its own there.  copyArchive's main reaches 8 writers and stays.  A mover whose def is not found in the corpus is
kept, as S1 keeps one.

*Changed (P26a, 2026-11-25, the investigator's u3 / u29 MJ-assigned-stuck 1; walk w5's W5-d):* a mover with no arm of
its own may hand the row on from a loop that drops its element before what the loop hands on: datasetManager's main,
whose ActivatorWithRuleThr.run appends a job to the list it hands activateJobs only past 966's `continue`, after
printing `{} skip since {}:{} is missing with rule`.  The map names such drops (`LoopCutNode`: the loop, the message, the
conditions it is printed under, the logs), which the querier did not read.  Before S2's stop here, the mover's logs are
asked by the key over the window as S2 asks them (`Rerun._loop_cut_turns`); records holding a cut's message to its end
(each `{}` any text: ActivatorThr's `... is missing` does not take `... is missing with rule`) of a function the mover
holds -- itself, or one defined in it -- are the row's turns dropped there: said, with the cut's conditions, and the
branch stops there (P26).  A message whose longest fixed text is under LOOP_CUT_TEXT characters is not read.  That the
conditions held is the map's reading of the code; the message does not say which of them did (W5-d: the same print where
Rucio could not be asked).  Measured on x65 with rr8's records, against 612f397 on the same records (40 s, 17 d and the
side sets): four stuck cases whose S2 stopped here now stop on the cut -- MJ-assigned-stuck and NJ-assigned-stuck,
ActivatorWithRuleThr.run's loop at 931 dropping the job at 966 5 and 6 times in the window (09:35 to 13:45 on 10-29 for
MJ-assigned-stuck: the hand's step 1), and MT-ready-stuck and NT-ready-stuck, getTasksToBeProcessed_JEDI's loop at 3295
/ 3297 dropping the task at 3327 / 3329 (`skipping no pmerge or jumbo ...`) 32 and 64 times.  The first measure read none
of datasetManager's records: a message that begins with a hole has it read off as the record's mark (the PandaID), so a
record is matched with its mark before it too.  No other case moves.

### K27. A value computed from a statement's rows in Python is read as the rows

S1 takes no mover from a statement the map says aggregates (`ReadSiteNode.result`), but that fact is the SQL's own.
A function that selects rows and computes from them in Python hands on values, yet its statement's `result` says rows,
and the map's carry holds a value computed from a part as the part, so its crossings are read as handing rows (the
map's U1, 2026-10-26).  `getScoutJobData_JEDI` 658 / 670 select one row per finished scout job and return medians,
maxima and averages of their fields; the callers reading them, `setScoutJobData_JEDI` and `retryTask_JEDI`, are
crossings, and S1 keeps both as movers of `JobSpec.jobStatus=finished` (K14), though neither moves a job's status.  No
case of mine asks `finished` (2026-10-26); not counted map-wide.

*Shows:* a kept mover in S1 that the rows reach only as a value computed from them.
*Revisit:* when the map says per crossing whether it hands rows or values computed from them (its U1).

### K28. A write keyed by a statement's rows is the statement's whatever column fills the key

Past a selecting statement's region, S1 takes an arm of the owner's as the statement's where the map says the
statement's rows fill the key the arm's write names its row by (`keyed_arms`, the map's `KeyFrom`, 2026-10-27):
`prepareTasksToBeFinished_JEDI` keys the writes of its later loop by the `jediTaskID` its statements at 3723 and 3768
select.  Whatever column of the rows fills the key counts, and an arm's path condition is not read against the rows'
values, here as in the region.  The map's v says both on each `rows` source -- the select item filling the key
(`column`), whether the write names the rows themselves by the table's whole key (`same_rows`), the values for which
it never runs (`never_at`) -- and S1 does not read them here: on x13v4k (M 03c3237), of the 55 arms keyed so over
six subjects, 47 are keyed by a `same_rows` source, 5 by a part of the key from the same column (the rows and more:
`throttleUserJobs` 1746, `unThrottleUserJobs` 1844, `restartTasksForContentsUpdate_JEDI` 1839 / 1884,
`resetFileStatusInJEDI` 2083), 3 by a column the map did not read (`insertFilesForDataset_JEDI` 1116 / 1143), none
by another column and none at a value in `never_at`: reading them would move no row.  The example here before,
`getTasksToBeFinished_JEDI`'s 1705 under `if taskStatus == "scouted":`, kept as 1676's at `prepared`, `passed`,
`tobroken` and `toabort`, holds no more: its branch says the row precondition `status=scouted`, so `arms_of` leaves
it out at those values (`refused_arms`).  An
arm whose key the map did not read (no bind map, no bind found, a value not followed) keeps the owner too, said.  So
does an arm set on an object no write in the function persists (the map's KeyFrom of no term, AK-2: the object's
fields handed to a call, bound in a statement, returned, kept in what the function was handed, or no use found):
there is no key here to read, and the write that persists the value, if any, is the caller's or a callee's; it is
said with the object and where its fields go, not as a key the map could not read.  On x13ak8k (the map's 5fab70b),
over every subject: 3 (statement, value) pairs, none of `JediTaskSpec.status` or `JobSpec.jobStatus` --
`datasetManager.run`@359's `FileSpec.status` `failed` / `merging` (713 / 745 / 958: a file of the job the function
hands on, which the map does not read as the job's, no use found) and `getJobs`@2743's `FileSpec.type` `output`
(2786: handed to a call and returned).  Rows reaching another function's key through calls (v's sources with `via`)
are not read as keying its arms: on x13v4k, 16 such records, each of a function S1 has as a mover of the value
already.  Not seen: an arm no KeyFrom names (`datasetManager.run`'s 858, `tmpFile.status = "ready"`; `getCommands`'
1824, an `IN` list of binds made by a join) -- such an arm is the statement's only inside its region, as before.

A statement of the owner's that takes its rows by a key the statement's rows fill hands them on to a write keyed by
its own rows (`key_chain`, through the map's read KeyFroms): `resetInputToReGenCoJumbo_JEDI` sets ready at 5038 the
files of 5026's rows, 5026 takes the job's files by the PandaIDs of 5009's rows, and 5009 takes those by 5001's
`datasetID` and `fileID` -- another table at each step, so neither the one hop nor `read_again`'s same rows saw that
5035 is 5001's (the movers re-scan's O6, 2026-10-29).  Whatever column fills a key counts at every step.  The other
way, an arm whose row the map names by a key it read whole, at every step, that the rows do not fill is not the
statement's.  Where every way S1 has of a mover is a statement of its own whose rows reach none of its arms so
(`elsewhere_arms`, `elsewhere_of`), S1 asks the map's reach of it as of a mover with no arm of its own (K14), those
arms left out of where the reach ends (`Rerun._rows_elsewhere`); where the reach writes no other value with nothing
left open, the mover is a writer that takes a row by its key (K16), said: `updateJobStatus`'s 294 selects the
co-jumbo jobs `waiting` and sets their modificationTime alone, 262 the jobset's `activated` ES jobs alike, and its one
arm, 241, writes the pilot's own job by the `PandaID` it is handed.  On M d62d62d's census (lm10) the class holds 5
(value, mover) rows: those two and `updateJob` at `JediFileSpec.status=running` (596 checks input files in one branch,
618 writes output files in its `elif`) move to by key; `insertFilesForDataset_JEDI` at `finished` stays (its reach
leaves 2 calls open), said; `resetInputToReGenCoJumbo_JEDI` at `running` is keyed through its chain.  An arm whose
key, or a key on the way, the map did not read keeps the mover as before.

Rows that can be the statement's count as its own (`same_rows`; the map, 2026-10-31): a statement on the way that
takes one table by a term on a column the selecting statement compares too, every such term of the two filled from
the same sources and none a value the map did not follow.  `insertFilesForDataset_JEDI` sets lost at 1113 files of
757's rows, the dataset's, and 923 selects the dataset's ready and pending files by the same `jediTaskID` and
`datasetID` (datasetSpec's): a file 923 selects can be the one 1113 writes, and read as another row S1 moved the writer
to by key at `ready`.  A term only one of them compares narrows its rows, not where they come from.  On C4b
(x13xiiiC4bm), over the nine subjects the movers census asks, 18 (value, statement, write term) rows are keyed so and
not by the statement's own rows; that one moved S1's verdict.  The others' owners are movers by another way --
`throttleUserJobs` at `activated`, `unThrottleUserJobs` at `throttled`, `resetFileStatusInJEDI` at `finished`,
`insertFilesForDataset_JEDI` at `pending`, `_read_unprocessed_inputs` at `ready` -- and only the mover's line can
move.  A write whose terms are filled from the values the selecting statement compares, with no statement's rows, is
not read so: `updateJob`'s 619 names its file by the `job` file's fields 597 compares, but 597 and 619 are an `if` and
its `elif`, which S1 is not given; read alike, 619 would be kept wrongly.  A term the two fill otherwise is not
read either (`insertFilesForDataset_JEDI`'s 283 takes the parent task's files by `parent_tid`), nor rows of another
table naming the same object (`getTasksToExecCommand_JEDI`'s 4339, a command naming its task: K16's writer by key).

*Shows:* the mover's line "<statement> selects the value, and its rows fill the key of the write(s) at [...]" -- with
"(<arm>: <term> by <function>@<statement>'s rows, which take the same table by the same values)" where only rows
that can be the statement's fill it --, or "...
the map could not read what fills the key of the write(s) at [...] (<terms and why>): kept", or "... no write in the
function persists the value(s) set at [...] (<object> (<where its fields go>)): kept" (the two joined by ", and "
where a statement has both); for rows that reach none of the arms, "the rows <statements> select(s) reach none of its
arms [...]: ..." -- "a writer that takes a row by its key" or "; kept: <the reach>" --, the entry's reason `K16` or
`K14` with the reach.
*Revisit:* when a census on a new map finds an arm keyed by another column or at a value in `never_at` (v's fields
make both readable); with objects followed across a call (a field set on an element of a container handed on, a key of
an object a call returns); with the branches of one turn read as exclusive, when terms filled by the same values can
be read alike too.

### K29. A birth is no arm only where the map says every write on its lines makes the row

A write that makes the row moves no row off the value, yet the map holds an INSERT's values as junction branches,
and S1 read each as an arm: `insertFilesForDataset_JEDI` INSERTs files ready, staging or pending (455 / 887 / 892) and
was kept as a mover of `JediFileSpec.status=finished` and `ready`; births stood among the writers by_key_of asks (the
movers oracle's rounds 3 and 4, 2026-10-27).  Now `arms_of` leaves out a branch each of whose lines (`line`,
`other_lines`) is written only by KeyFroms the map marks as making a new row (`births_of`, `is_birth`: the map's
`new_row`, its statement's mark on each KeyFrom of an INSERT), and says so with the map's why where the owner is
still listed (K29 in S1's entry and L2's line).  A writer each of whose writes of another value is a birth has no arm
left: it leaves the movers by key (K16) and L2's list as any writer with no arm does, and no line says it --
`getTasksToRefine_JEDI` (1184, registered) at `JediTaskSpec.status=finishing`, `ppEventServiceJob` (5556 / 5558 /
5560) and `makeFakeCoJumbo` (4509) at `JobSpec.jobStatus=activated` and `running`.  A line no KeyFrom names, an INSERT the map did not read, an entity moved within its class (an archive),
a row rewritten (DELETE and INSERT of its whole key), a call that updates the table too, and a line an UPDATE writes
too stay arms: errs on keeping.  An object of the table's class handed in is not followed to where its key was made
(None): `insertNewJob`'s new jobs, whose PandaID `TaskBuffer.storeJobs` takes from the sequence, stay arms.

The same fact answers who wrote a statuslog row (H2, F1): a write that makes the row writes no row that was there, so
where the statuslog holds a row of the key before the one asked, a reading's birth lines are no candidates, and a
reading left with none goes (`_unborn`, `held.row_before`): `ppEventServiceJob`'s new jobs, INSERTed activated with a
sequence's PandaID, did not write a job's 'activated' after its 'defined'.  For the row's first status, a tie at the
second the log keeps, or a value held beside the status (`JobSpec.computingSite`), every reading stays.

K14's keep reads the same fact: the map's reach (`reach.moving_off`) reads arms off the junctions' branches as
`arms_of` does but knows no KeyFrom, so a mover whose own def holds births alone was kept -- "its def holds an arm
moving it off by the map's junctions ..., though S1 counts none" -- `updateJobStatus` at `FileSpec.type=input` and
`pseudo_input` by its new FileSpec of type zipinput (434, KeyFrom 438).  The reach is handed the junctions without
their births (`unborn_junctions`), for a mover's own def and for the writers its calls reach alike.  On M 5aca5a4
no verdict moved by it: `updateJobStatus` is kept now because its reach leaves 2 calls open
(`push_job_status_message`'s `mb_proxy.send`, ...), and 27 reach texts lose writers of births alone
(`ppEventServiceJob`, `makeFakeCoJumbo`, `increaseSeqNumber_JEDI`, ...).

An arm on an object no row holds is no arm either.  The map's OS (ix) says on a branch that the records prove its
object is held by no write of its class's tables, or by none that takes it whole or by the attribute (`off_row`,
`no_write` or `not_taken`: a spec the function makes and drops, `getTaskWithJumbo_JEDI`'s useJumbo, `checkAllEventsDone`'s
FileSpec), and its readers -- derive-strategy's readings (H1), `reach.moving_off` -- leave it out.  The querier's
door to the writers (`Rerun._writers_of`, which S1, L2 and the mover census read) leaves those branches out too
(`on_rows`), and a junction left with none, its owner no writer.  On ix's map (x13ixO1m, 20 such arms, none on a
status) one census row moves: `checkAllEventsDone` at `FileSpec.type=input`, kept by its arm 1275, has no arm of its
own and reaches no write, so it is dropped (out/ix/or-predictions.txt).  A dump built before OS has no `off_row`.

*Shows:* "<owner>: its writes at [...] make the row (births: sequence at 623): not arms"; result.json's `births`; a
writer with births alone is absent from the movers; H2 / F1: "the key's row was there before 'activated' at ..., so
its writes that make a row are no candidates: ppEventServiceJob [5556, 5560] (births: sequence at 5706)".
*Revisit:* when the map follows an object handed in to where its key was made.

### K30. A statement no placed caller runs persists nothing

The map says of each KeyFrom the routes into its statement's function (`routes`, as `Calls.routes` places them), those
on which the statement never runs by the constants the route hands (`out_on`: an if holding it, an exit before it),
and whether a route is left open (`routes_open`: a call by the function's name placed nowhere, a route cut).
`retryJob`'s in-place UPDATE (4146) is under `if not getNewPandaID:`, and every placed caller (TaskBuffer 1127,
copyArchive 704 / 814 through TaskBuffer 815) hands True: the old row keeps its status, its only write the error code
and diag (4202-4207), and what 4016 sets (`job.jobStatus = "activated"`) goes to the new row's INSERT alone.  S1 kept
retryJob a mover of six statuses by 4146 (the movers oracle's O5): `failed` by its keyed way, `assigned`, `defined`,
`pending`, `waiting` and `starting` by the rows `lockJobsForReassign`@846 and copyArchive's `main`@696 hand it.  Now
S1, H2 and F1 read no KeyFrom whose statement never runs from a placed caller (`never_runs`: routes > 0, every route
in `out_on`, none open; `key_froms`, the one place they read the records): 4016 is then written by a birth alone, no
arm (K29).  Measured on M's dump with the field put on its 5 such records: retryJob leaves `failed`; at the five
statuses handed to it, it stays as K14's (no arm of its own; its reach leaves 5 calls open: `file.pack`,
`file.bindUpdateChangesExpression`, `file.valuesMap` on an element of `job.Files`, ...), so the oracle's O5 holds
there until the reach places those calls.  H2 / F1: 4016 is no candidate for an 'activated' after a row before
(A-rec, N-rec: 7 -> 6 readings).  A statement with no route placed (the map leaves it open: reached from outside,
called from outside the corpus), one some route runs, and a dump without the fields are read as before.  A caller
outside the map's view (a test handing `simul=True`, a REST call) may still run such a statement: S1 errs on
dropping there, by the map's word that no placed caller does.  The other way, a route the map places counts
whatever calls the function it comes from: `makeTaskPending_JEDI`'s one route is JEDI's facade
(`JediTaskBuffer.makeTaskPending_JEDI`, routes 1, none open, no `out_on`), and the facade's one call is in a comment
(`AtlasTaskWithholderWatchDog` 118), so S1 keeps it a mover of `JediTaskSpec.status` `ready`, `running` and `scouting`
by its guard (the movers oracle's O2, 2026-10-25; read again 2026-10-29).  Telling a chain no entry runs from one an
entry outside the corpus does needs the callers above it to an entry point (the map's upward union, K15).

*Shows:* the writer is absent from the movers, as one with births alone (K29); H2 / F1: its line among the births a
later status leaves out; a writer with no caller above its route stays a mover, said nowhere.
*Revisit:* a statement some routes run, read per way: none of S1's rows rests on one on pin k (the map's iv,
2026-10-28), and the way would need the hand-off call's line (`lockJobsForReassign`@846's rows reach `retryJob` at
copyArchive 814, not from `lockJobsForReassign`).

### K31. Rows read again are handed on whatever test the call runs under, and to a function that may write other rows

S1 follows a selecting statement's rows into a statement that reads them again (`read_again`; the map's v: a read
KeyFrom whose `rows` source is the selecting statement's, `same_rows`, the value not in its `never_at`) and hands them
on from there as from a selecting statement's region, to writers only, one hop: `getTasksToBeFinished_JEDI`@1676 ->
1731 -> `post_process_tasks`, a mover of `passed`, `prepared`, `tobroken` and `toabort` (the movers oracle's A11).
It overclaims in two ways, as the region does:
- a call is taken whatever test it runs under.  `prepareTasksToBeFinished_JEDI`@3723 -> 3896 (`sqlRT`) ->
  `setScoutJobData_JEDI`, whose call at 3958 runs under `taskSpec.status == "scouting" or jediTaskID in
  set_scout_data_only or (taskSpec.status == "ready" and ...)`; `set_scout_data_only` holds only tasks `sqlEA` adds,
  and 3723's are not among them (`jediTaskID not in jediTaskIDstatusMap`), so for 3723's rows the call runs at
  `scouting` and `ready` alone, and S1 keeps `setScoutJobData_JEDI` a mover of `merging`, `preprocessing`,
  `throttled` and `running` too.  What decides it is a set's membership, filled under a test on another statement's
  rows: a `never_at` on the call, read as a source's is (a test on a name holding the rows' column), would rule none
  of the four out.
- a function reached may write other rows than those it is handed: `reassignJobsInPreassignedTask_JEDI`@5755 ->
  `killJob` 991 (through 5759) -> `killEventServiceConsumers` and `killUnusedEventServiceConsumers`, which kill the
  job's consumers, kept as movers of `JobSpec.jobStatus` `activated`.
On x13v4k (M 03c3237), over six subjects: 12 (value, mover) pairs come -- 6 right (`post_process_tasks` x4,
`setScoutJobData_JEDI` at `scouting` and `ready`), 4 and 2 as above -- and no other mover, why, arm or reach moves;
of the cases, D's L2 alone, where `killEventServiceConsumers` and `killUnusedEventServiceConsumers`, by key already,
are given 5755's rows.  Handed on to every function the statement reaches, writers or not, 35 more pairs came, each for
K14 to drop or keep by its reach, and D's L2 no longer ruled out `updateRelatedEventServiceJobs` (its arm refuses
`activated`) nor `recordStatusChange`: hence writers only.  A miss costs more than an overclaim here: a mover kept
is asked, one left out is not looked at again.

A selecting statement's own crossings no longer overclaim so where the map reads the routes back up: a crossing takes
only the values those routes select (`crossing_values`, the map's `crossing_selects`, XB, 2026-10-29).  1898 in
`_get_tasks_datasets_with_unprocessed_inputs` adds `tabT.status IN (statusForJobGenerator())` only where no
`target_tasks` is given, and its rows reach `setCloudToTasks_JEDI` only back up TaskBroker 259, which hands
`simTasks`: S1 kept it a mover of `JediTaskSpec.status` `preprocessing`, `running`, `scouting` and `topreprocess`, and
no more; `getPandaIDsWithTaskID`@95 filters failed / cancelled / closed only under `unsuccessful_only`, which task_api
432 hands `killJobs` False.  An owner the map gives no values (reached from the statement's function, by a way no
route matches, or from a statement with no route read) takes all the statement selects, as before.  A re-read's
crossings are not narrowed so: the map gives the field on a selecting statement, and a statement reading rows again
by their key selects no value of its own.

*Shows:* the mover's line "<statement> selects the value, and <statement> reads its rows again and hands them to it",
or "..., and they fill the key of the write(s) at [...]".
*Revisit:* with a reading of the test a call runs under on the rows' values, through what a set the function fills
holds; with whether a function reached writes the rows it is handed (its write's KeyFrom).

### K16. S1 asks a writer that takes a row by its key over the window's last part only

S1's movers are the statements' (`movers_of`): the functions the rows of a statement selecting the value reach, and
the writers whose write requires the value (`guarded_by`).  A writer called with the key -- the pilot's report into
`updateJobStatus`, a kill command into `killJob` -- is in neither for `JobSpec.jobStatus=running`, whose
`guarded_by` is empty.  S1 takes them as L2 does (`by_key_of`: a writer with an arm moving the value off that no
statement gives rows) and follows the runs found, but asks their logs over the window's last part (`STUCK_SPAN`)
alone, not the rest a mover's is asked over: they are mostly the DB proxy's, and the rest is days of
`panda-DBProxy.log` on every server machine -- Fr2's 3.7 days on 8 machines about 35 GB grepped (tmaeno, 2026-10-26).
So a writer that ran and stopped before the last part is not named, and none of them is ruled out (K19's window).
`by_key_of` is every writer no statement gives rows, not only the per-key ones: on pin k (dce1e07's dump) 32 for
`jobStatus=running` and 28 for `status=finishing`, bulk methods whose selection the map does not link and the
setupper's helpers among them, against 3 and 1 movers.  A mover whose rows reach none of its arms, and whose reach
writes nothing else, is taken as one of these (K28): `updateJobStatus` at `waiting`, its 241 the pilot's own job.

*Shows:* said ("... from <the last part's start>, the window's last part, which alone is asked of a writer that takes
a row by its key"); result.json's `reached` `key`.
*Revisit:* when a stuck value needs the writer that ran and stopped: the rest asked, the smaller logs first.

### K17. Stuck reads the movers' statements at one moment only

The rows file's values, `after` among them, are the row's columns as read when the file was built: the rows file
says when (each value's `as_of` and `after`'s, the client's clock, a lower bound), a moment near the window's end but
not the statuslog's `as_of`, which is the database's clock and another instant (Fr2: 13:11:50 and 13:11:59; e1,
2026-10-15).  S1 reads the statements at the moment the values were read; a rows file that does not say is read at the
statuslog's `as_of`, and the header says so.  A column may have held other values earlier in the window.  So S1's
readings (`_read_at_as_of`) drop no mover and remove no ask: a mover that rewrites the column it compares refuses the
row between its passes -- TaskCommando's `getTasksToExecCommand_JEDI@4591` asks `modificationtime < now - 5 min` and
runImpl sets modificationtime on each pass, so at G's as_of the row is refused, though runImpl took it 70 times
(tmaeno, 2026-10-15).

*Shows:* said (each reading is marked "a reading, not a drop").
*Revisit:* with the map's work on which columns are written in a window, and by whom.

### K19. S1 does not follow a mover with no run of its own found

S1 follows a mover only where a log asked for it holds a run of the key in the window asked (`of_mover`).  One whose
every ask was answered and none held such a run is not followed -- but not ruled out either: absence needs the rule
of K15 (the whole window searched, every log its process writes to, and every run that reaches the arm bound to
print a string the asks search by).  Since build order 2a S1 searches the whole window for such a mover (K5).  The
third premise (`prints_naming`) holds where, before every arm, a line the map says runs on every path
(`Branch.must_prints`) has a hole it says holds the written row's key (`must_names`, the row's key being the rows
file's column holding the key asked).  Since xviii the map reads such names in the message, the run's mark and an
SQL arm's bind map (`MustName.part`), and says whether it read them over every must print whole
(`Branch.must_names_whole`).  Where it did and none names the key, the premise does not hold (False): a run need not
print what the asks search by.  Where it did not, an arm with must prints and no such name leaves the premise
unknown (None).  On xviii's dump (out/j3l of the analyzer handover, l3e's runs), 411 of the 1114 S1 movers with
premises move from None to False so (True 311, False 271, None 121 stay); no verdict moves, since `did-not-run`
needs True.  The False errs one way only: a print holding the key where the map does not see it (TaskCommando.py:155's
mark holding the value the key is assigned from; a hole printing a whole object, `str(job)`) keeps a mover from
being ruled out, never rules one out.

Judgement 3 is one part, S1's and L2's (`Rerun._absence`): its asks over the window's last part, the part before it
for a mover not reached by its key, and its premises.  The window is one rule with its end a parameter
(`windows.last_part`, `rest_of`): stuck's as_of, late's move.  L2's use is K15's.

Before xviii, on pin k (dce1e07's dump, out/p3 of the analyzer handover), with the names read off an attribute
write's message only, the
premise can hold for 2 of the 22 arms of the movers S1 keeps for `JobSpec.jobStatus` (datasetManager's run 735,
retryJob 4016) and none of the 57 for `JediTaskSpec.status`; a mark holds a key column of the class on 7 and 39, the
written row's or not -- retryChildTasks_JEDI's is the parent's, its arm writes the children.  And most of the owners
S1 keeps (11 of 18, 9 of 13) have an arm whose runs print no row's key -- a bulk run marked `vo={} label={}` or by
time, or no line before it on every path: a search by the key cannot show such a mover absent at all.  result.json
says, for each mover with no run found, which of the three hold (`premises`: `window`, `logs`, `prints`), and
`did-not-run` where all do.
`JobSpec.jobStatus=running` (Fr2) had five such over the last 6 h: `Watcher.run`, `copyArchive.main`,
`TaskBuffer.killJobs`, `analy_pmerge_jobs_wait_time` and `get_site_strr_stats`.

*Shows:* said ("no run of its own found in [...] over the whole window: not followed, though not ruled out", or "...:
it did not run (judgement 3)"); result.json's verdict `no-run-found` or `did-not-run`, with its `premises` (prints:
"the lines before the arm(s) at [...] were read whole and none names the written row's [...]").
*Revisit:* when the map sees a key a print holds through another value (a key chain, a whole object printed).

*Changed (2026-11-22, the harness's finding on 7aed7aa):* a branch whose must names hold no hole of a key column of
the written row, but keep one with row "" and a `why` (`MustName.why`: the hole reads a key not shown to be the
written row's -- archiveJob's 1272 `job.PandaID` in the mark for 15 of its 16 arms; Watcher.run's `str(pandaID)` on
the map's x18o), is not known (held None, "the lines before the arm(s) at [...] print a hole of [...] the map does
not show is the written row's (<why>): not known"), not a whole read naming none (held False).  The verdict is the
same -- the logs are not asked either way -- the reason and the side it counts to (a map-side tie, not PanDA's) differ.

*Changed (P32, 2026-11-22, the investigator's u3 MT-scouting-stuck 1 and walk w2):* a mover found with no run of the
key is no longer ruled out (judgement 3) or left (K19) where it is a selection whose runs' marks hold no hole of the
class's identity and whose statement H reads a term of (`Rerun._unkeyed_selector`).  prepareTasksToBeFinished_JEDI's
mark is `< vo=… label=… >`, and it prints the key only where it takes the row (3766), so a search by the key finds no
pass that did not take it.  Such a mover goes to S2, which finds no keyed pass and reads what the selection waits on
(K77's H, stuck).  The other movers are read as before.  The premise: its passes ran in the window.  The records of
its key-less passes are not asked here.  It applies to a stuck question's S1 alone.  A late question's L2 handed such
a mover on, and S2 then ruled it out by its keyed passes ("no pass ... with the key in the stay", K15) before
reaching its H.  That said again what judgement 3 had said, and on q32 it only added a branch to NT-ready-late and
NT-throttled-late.
*Changed (P85, 2026-11-22, the investigator's u23):* such a mover's S1 reading of a take by the row's own time column
(`_stuck_value_takes`, P25 (i)'s rest) runs too: P32 had handed it on before that reading, and MT-scouting-stuck lost
"sqlEA took it at 13:54:18 (assessmentTime, the row's value), and that pass printed no key at 3766, so totFinished was
0 then", which u22 scored ok.  Both are said now: the take in S1, what the main selection waits on in S2.

*Changed (Q4, 2026-11-30, the 12 STOPs with every hand stage ok, NT-exhausted-stuck 3-5, delegated design):* S1
stopped on "a mover with a run of the key in a log to hand" wherever no mover ran.  It did so even where every mover
was ruled out by what S1 read, and the window was searched whole.  Each was ruled out by its history (P1), by its
selection refusing the row, or because no read reaches it (`RULED_OUT`).  None moved the row then, each for the
reason said: that answers why the value stayed.  Now S1 ends there (`_every_mover_ruled_out`: "none of the N
mover(s) moved it in the window: each is ruled out above (...)").  One not ruled out (no run found, K19), one that
ran, or a log not searched over the whole window keeps the stop.
Measured (qgx against qq1, as Q3's): no case moves.  NT-exhausted-stuck has every mover ruled out but one,
JobGenerator.runImpl (K19).  Its arms' recorders wait on the map's HP-5 part A (an arm on an object the function
holds itself, persisted by a later call).

### K25. S1 does not follow a function that prints nothing of its own, and H2 stops where no writer has a log

A function the map has no prints of its own for (`prints_nothing`) has no run of its own in a log, so S1 does not
follow it.  Before, a run found in its logs was read as its own wherever the run's mark named no method (`of_mover`),
and S2 then took the function's one arm by elimination with nothing read: `JediTaskSpec.setOnHold`, no logs of its own,
was looked for in the selecting statements' -- TaskCommando's, which never calls it -- and Fo's TaskCommando run became
"every pass left by setOnHold:807".  Where such a function's write moves the value, the map places it at each call as
an arm of the caller's (JobGenerator.runImpl's 642 `pending`, setOnHold's own test in its path condition marked
`[in setOnHold()]`, K24), and the caller's run is read for it.  One whose write no caller's junction places is not
read at all.  On pin k (dce1e07's dump): 2 of the 60 writers that take a row by its key in Fr2's and G's values
(setOnHold, adder_gen's finalize_job_status) and 1 of the movers S1 keeps over the census (TaskBuffer.updateJobs, one
value of `JobSpec.jobStatus`).

H2 reads such a writer, where the map's history pair places its arm (`attr_time.arms`), at the pair's caller: the
call on the way to it (`HistoryPair.point`) is the candidate, judged on the caller's run (`Rerun._h2_candidates`,
`StandIn`; attr-time-shape.md 5).  The call is shown run by a row on every path through it, or by two of the caller's
rows printed in a row that only a path through it prints (`which_ran.rows_around`, the map's `flow.passes_through`:
TaskRefinerThread.runImpl's 205 and 563 around 211, extractCommon).  That says the writer was called, not that its arm
wrote: the arm's own path condition is read in the row's values, and what is not read -- or, above level 1, the
functions between the call and the writer -- is left open, a premise of "may have written" (K38).  Counted on the
harness's attribute cases (pin m, x13M110m, 2026-10-29, out/attr/attr-pass-summary.txt): 41 of the 46 arms that print
nothing are placed, at 24 calls; at 10 of them two rows can show the call ran, at all 24 two rows can stand around it.
A writer no pair places is asked in the logs its reading names (`rows.own_log_files`).  Where no writer of the subject
has a log -- each prints nothing, no pair places it and its reading names none -- H2 stops on that before it asks
(`_writer_logs`); before, it asked no log and stopped on "a run of <key> at <t>", as if the logs had held none.  Only
where the map places the prints (`ROWS_FROM=graph`): else the readings' logs stand.

*Shows:* said ("the map has no prints of its own for it, so no run in a log is its own: not followed"); result.json's
verdict `prints-nothing`.  H2: the caller's line among the candidates, "rows a and b printed in a row, which only a
path through it prints"; "a log to look for a run of a writer of <subject> in (<functions>: the map names none;
KNOWN_ISSUES.md K25)".
*Revisit:* where a caller's junction does not place the function's write; for H2, when the functions between a
level-2 pair's call and the writer are read.

### K26. S3 reads what an arm that ran wrote only from a row after it in its own block

Where every pass leaves by an arm that writes the subject (S2 takes the arm itself), no guard kept the passes off
it, and S3 reads what the arm wrote: a `runtime(<name>)` outcome, by a row after the arm in its block that prints
`<name>`, nothing binding it between (`lines_after`).  The value observed in every pass ends the answer: the mover
ran and wrote it again -- Fr2's updateJobStatus, arm 241 in 12 passes, "old=running new=running", the pilot's
reports.  A literal outcome, several outcomes at the line, a name printed only before the arm or past a binding, or a
value other than the one observed stops S3 and says which.  The pass-wide printed values leave such a name out on
purpose (`stable_holes`, rule 17): updateJobStatus binds `jobStatus` again at 228, between 51's `status={jobStatus}`
and the arm.

*Shows:* END "...:241 ran in every pass (12) and wrote jobStatus = 'running', the value observed: the mover kept the
value"; else stopped, with what is not read.
*Revisit:* when an arm that ran writes a name no row after it prints.

### K78. A source the map places inside a value is read where the read's steps reach its place, and stops otherwise

The map's ParameterFrom, GuardFrom and FieldFrom bindings hold two kinds of source: one that is the value, and one
that says where in the value it sits (`paths`, `[0]`, `.job`, `['error']`).  The second kind was dropped unread
whenever a source of the first kind was there too (64 ParameterFroms, 127 GuardFroms and 21 FieldFrom bindings on
x13zns), so a way that hands a container the code builds -- `JediTaskBuffer.updateTask_JEDI`'s `oldStatus` is
`[taskStatus]` from `TaskRefiner.runImpl`, beside the default `None` of other callers -- vanished from the ways read.

*Changed (K-4a, bundle K, 2026-11-18):* `sources._ways_of_the_value` reads such a source where the read's steps reach
its place exactly (an index and `[*]` are one place; a quoted key or an attribute only itself; a key held in a name is
no place known), with the steps after it, and leaves it off where another constant place is read; otherwise -- the read
takes a value holding it, or the place is not told -- the read stops, named (`parts-only`), whether or not a source of
the first kind is there.  The map does not tell a part on a way of its own (a literal container) from a note on a value
another source on the same way is (`x = obj; x.child = obj`), and route does not tell them apart either, so the stop is
the safe reading; on the 48 cases of 11-17 it moved no case.  `none_ways` reads such a part as an unknown way, and a
callee's test is not cut on a constant where one is unread.
*Changed (K-4a', bundle K, 2026-11-18; the map's (D), codemap-xliii c9136d7, x13zo):* where the dump gives a container
the code spells with its elements a source of its own (`KEY_CONTAINER`, `sources._containers_given`), every way holds a
source that is the value, so a part the read does not reach is a note and the read does not stop for it; the container
read whole is a value made of the literal (a constant-through way, never None), and a step into it takes the parts
beside it, not the literal.  On a dump without containers (x13zns, x13znd) the stop stays.

*Changed (P55's first piece, 2026-11-19, the investigator's u12 NJ-holding-late 2, delegated design):* S2 reads a pass
whose run holds no record after a row of the mover whose next statement makes a call (no print), the statement after
that printing a row the run would show, as stopped in that call: it did not come back from the call, and a raise from
it printed nothing in the run (`Rerun._stopped_in_call`, `_following`).  Where the statuslog holds no row from the
pass's start to the run that moved the value (L1's), what it set before the call did not reach the row: it moved
nothing, and S2 goes on as for a pass that took none of its candidates.  S3 stops on passes that all stopped
(`Blocked.stopped`): no guard kept them, and what kept another pass from taking the row between -- a lock its caller
takes -- is the lock timeline's question, not read yet.  NJ-holding-late: the Adder's pass on aipanda098 printed
'updating DB' (adder_gen 471), called updateJobs at 472, and never printed 'retU' (479).
*Premise:* a raise from the call would have printed in the run (AdderGen.run's handler logs it with the same mark); a
call that came back after the window's last record is not told from one that stopped.

*Changed (P55's lock timeline, 2026-11-19, delegated design):* where every pass stopped so, S3 reads the lock a caller
takes on the way into the mover (`agents.lock_before`: up the map's calls into it, a caller whose call into the chain
stands under a guard naming a local bound to a call of a database module's function with a lock write,
`agents.lock_writes`, an UPDATE setting lockedBy) on the row over the stay: its calls, each a take where it printed a
row every way to which runs the lock write first (`agents.take_rows`), else a refusal.  Where some call took it and
the first call was a take, the stop names the takes, their spacing and the refusals between (`_lock_timeline`):
NJ-holding-late's lockJobOutputReport took the row at 15:35:38 (093), 15:46:24 (098) and 15:56:45 (090), 0:10:46 and
0:10:21 apart, and refused it 13 times.  The width is the settled clock offset of the lock's lockedTime compare on the
map's readings of the routes through that caller (`_lock_width`, `call_readings`); where it is settled and every
refusal came within it of the take before, every later take past it after the one before, the stop says the lock a
pass took kept the others off for its width.  On x14ks it is not settled -- the map's condition value needs
lockJobOutputReport.time_limit: add_main's `taskBuffer: Any` stops the call (a PanDA annotation), and `lock_interval`
is a closure read (the map's CLO) -- so the stop says why each later take came when it did is not read.  On the map's
probe x14ou (both in) the route [TaskBuffer.py:2506, add_main.py:115] settles it at 600 s.  No unlock's runs are read.

*Changed (P55's rest, 2026-11-20, the investigator's u4 NJ-holding-late 2):* the stop also says, after each take but
the last, the run of the key in the mover's log (the one S2 read) on the taking machine that began at the take before
the next one, its span, and, in a log read whole, that no other run of the key followed it there before the next take
(`_takers_ended`): 093's from 15:35:38,457 to 15:35:40,792 and 098's from 15:46:24,641 to 15:46:38,283, nothing of the
key after either there -- the pass that took the lock ended there and the lock stood.  And the refusals by machine with
their times (090 once, at 15:46:25,017, a second after 098's take).  Where each taker's pass stopped is S2's reading
(098's in the call at 472); 093's run is not shown to be a pass of process_job_report (K69), and its stop is not said.

*Changed (P55's unlock, 2026-11-23, walk w13's W13-a):* the stop reads the other writers of the columns the lock's
clock term tests -- the map's junctions of Job_Output_Report.lockedBy and lockedTime other than lockJobOutputReport:
unlockJobOutputReport, which sets lockedTime 9 min back at 2348, so a take can come a minute after it -- on the key
over the stay (`_lock_writers_read`).  None ran: no take was undone between the takes, and each lock stood until a
later take took it (judgement 3's premises: the records cover the stay, the writer's runs print the key).  One that
ran is named with its runs.  Where the width is not settled, the map's stop of the call into the lock says why
(`_lock_call_unplaced`, `call_stops`): add_main.py:115 on pin s, "the receiver's class is not declared" (`taskBuffer:
Any`; the current version declares TaskBuffer, and the map places the call on its pin v).  The width's ParameterFrom
(lock_interval 10 at 57, handed at 119) is the map's rule for a parameter a record needs (AX, AZ-1 / AZ-2).  *Not
read:* which way after 472 the stopped pass took (no 479, no 128 / 130, no unlock or delete: it neither returned nor
raised to AdderGen.run's handler at 126) -- the map's AZ-3.  Measured (q6c vs q6b, 0a90cc2's x23s): NJ-holding-late's
STOP says the call at add_main.py:115 is not placed and that unlockJobOutputReport has no run of the key over the
stay in panda-DBProxy.log or panda-JediDBProxy.log (answered from the case's records, no new ask); no other run
reaches it.

*Changed (P55's shape, 2026-11-22, walk w6's W6-a, the investigator's u4 NT-defined-late 2):* the first CF pass that
made the task's inputs ready left the task defined.  S2 read that it ran no arm (746, 765 and 774 are not in its run)
and that it left by raise@415 or break@658 "or ran on past them", and S3 stopped on "a guard the passes made false
against every arm".  The walk showed that neither exit leaves the turn.  415 is caught at 457 inside the task loop, and
658 breaks the dataset loop; both go on to 739-748 and would print 746.  `Rerun._turn_unended` reads this from the
map alone: an exit whose `ExitKeeps.turns[].ends` is empty for a loop goes on in that loop's turn.  The turn then ends
only by one of its other exits (excluded above) or by falling off the body.  Every way off the body prints the
`FallOff.before` rows (790 'done').  Where none of those rows is in the run, the turn did not end.  The cause was an
exception no handler caught (runImpl's mark-less 139) or the process stopping, and which one is not read.  The calls
every way off the body makes (`FallOff.must_calls`: unlockSingleTask_JEDI at 777 / 781) did not run, so the task's
lock stayed.  S2 says this per pass, and where every pass is so read, S3 ends: none of them moved the value.  *Not
read:* that the lock then kept CF's next selection off the row until the watchdog's unlock (the next stage), and
whether 139 is in the machine's log.  The map's AB (an uncaught exception's exit in exit_keeps) would let the second
be read.

### K80. A source that ends at several places is read at each

The map's HeldSource holds every place a source of a ParameterFrom, GuardFrom or FieldFrom binding ends at (`at`;
"several where ways ending at one source at several lines are this one"): feed_contents_to_tasks' `taskBroken = True`
ends at 298, 453, 640 and 714, its `line` 714.  The querier read one place, `at[0]` or `line`: CRO (ii) ruled a way
out by the tests at the first place though another place's kept it (546 parameter sources with several places and a
route on x21abcs), a parameter's way ended and was bound at one place (S2's (a) told its constants apart by that
place's `if`, P20's `guarded_ways` read that place's guard), a guard's end was placed at `line` alone (taskBroken's
at 714, not at 298 inside an `except`), and a returned object was read as filled from one row, or an exception's
field by its handler, at the first place alone.

*Changed (AT, 2026-11-23, from the map's answer to AY):* `sources.places` is every place; `_uncut` reads CRO (ii)
place by place (a callee's test at a place rules out the way to it; a route's call's test rules out every place),
and `_cut` rules a source out only where every place is, saying nothing where one is left; `_param_source_ways`
gives a way per place left for a way ending at the source itself, bound at its place's line (`_ends_at`); a guard's
end placed by the source's own line is placed at each place (`_at_places`); `_returned_row` reads every place (None
where one is not so filled) and `caught_names` every handler.  A source with one place reads as before (on x21abcs its
`line` is its place in all 35644).  Still one place: `End.returned_line` and `Way.elements_of`, said, not decided by.
Measured (q6b vs q6a, 0a90cc2's x23{s,d}): no output of the 57 runs moved by it.  On the dumps, of the parameter
sources with several places and a route (546 on x23s, 527 on x23d), 12 now rule out one place by its own test
(ddm.py:1147 under `items == [] and (not use_file_lookup)`, use_file_lookup True from DataCarousel.py:927; 1139 kept)
and 2 keep the places another place's test had ruled out with it (setErrDiag's `diag` None at 449 and 454 beside 447
under `mergeScout`; `num_avalanche` of _get_datasets_with_unprocessed_inputs beside 2290 under `to_skip`), on each
pin; feed_contents_to_tasks' taskBroken = True ends at its four places on x23d.

## L2 -- the movers of a late value (`Rerun.missed`, `Rerun._movers_in_window`)

### K15. A writer that takes a row by its key is ruled out only by judgement 3, and one that ran is followed alone

Every writer with an arm that can move the value (`arms_of`) gets judgement 3, S1's part (K19), over the stay
(`Rerun._late_absence`; tmaeno, 2026-11-01).  The window is S1's rule with the move for as_of: from the stay's row
less SLACK, no earlier than the move less STUCK_SPAN, to the move, and the part before it for a writer not reached
by its key.  Ruling one out needs more than finding no run: the whole window searched in every log its process
writes to (a DB proxy method writes `panda-DBProxy.log` or `panda-JediDBProxy.log` by the process that called it), and
its runs bound to name the key.
- Its logs are asked only where the two premises the map decides hold (every log to hand, every run printing the
  key); otherwise a run not found would rule nothing out, so it stays `by key` (or `could have`) with the premise
  said.
- On today's cases (l3e's results, xviii's dump, out/j3l): 63 of the 360 (case, mover) pairs L2 leaves are asked (66 hold both
  premises on the records door; D runs on the file door with two logs).  A
  stay longer than six hours (D 152.6 h, Fr1 93.2 h) is asked over its last six for a writer reached by its key, so
  nothing is ruled out there.
- An ask no record answers is kept for the asks file and the walk goes on: L2's movers are the answer's context, so a
  late case ENDs with asks.
- A writer that ran on the key in the window goes on alone, beside the mover that moved the value (`Rerun.missed`'s
  Fork; analyzer handover qk-design.md (M), M3): S2 reads its passes in the stay (`Passes.stay`), and S3 why they did
  not move the value -- datasetManager's finisher cycles on MJ-transferring-late, each "Finisher : Wait" with
  'endTime < timeOut' false.  One whose runs all fall outside the stay (in the window's SLACK before the row) is
  excluded: it did not take the row there.

*Changed (P18's querier side, 2026-11-21, the map's AEX facts; qk-design.md, the section on an armed mover refused):* a mover each of whose
arms writes the row by a key only its own select's rows give (every KeyFrom of the arm's statement on an identity
column of the subject's class has only `rows` sources, of selects of the same function) is `refused`, its logs not
asked, where each such select has a condition every build holds that is false for the row all the window
(`Rerun._own_select_refuses`, read as P78b reads a caller's select) -- in L2's M2 for a late value and in S1's loop for
a stuck one.  retryChildTasks_JEDI and killChildTasks_JEDI pick children by `parent_tid<>jediTaskID`, never a task that
is its own parent; throttleUserJobs picks `maxCpuCount>:maxTime` with the map's 21600.  An arm whose key has any other
source, or a select whose conditions are not read false, is read as before.
- Measured as p18m / p18n over the 98 latest runs (Tef6, pv1, pv2) whose movers list one of the 16 movers the map
  gives such keys (x18as): no outcome moves, the asks files are the same, no `ran` or `moved it` is touched; 101
  verdicts go `refused`: retryChildTasks_JEDI 51 (39 `by key`, 12 `no run found`), killChildTasks_JEDI 49 (37, 12),
  throttleUserJobs 1.  The other 13 movers' selects are not read false: their conditions every build holds
  are none, or terms on another table's columns, a bind the map leaves open, or the clock.

*Changed (SWR-2, the map's b402017, x19f, 2026-11-22; my (d)):* the key may be an object's (no term: the KeyFrom's `attr`
names the identity column) and its rows a select of another function, handed in by calls (the source's `via`):
datasetManager's FinisherThr.run sets jobStatus at 735 on the jobs main hands it from lockJobsForFinisher@900.  A
select's pairs every build restricts (`restricts`) are read too: the class's status by the row's whole status history
before the window's end (`_status_history`), so a list a select picked before the window is covered, where that
history begins at a birth (its first state a value only an arm making the row writes: 'pending', not 'defined', which
resetDefinedJob writes too -- NR-J nInputDataFiles' history, cut by its retention, begins there; else the window's
value, as `_pair_fails` reads it; an arm writing a value known only at run time is read as writing no birth's value);
another column as judgement 3 reads it.  That select takes `jobStatus=transferring`, and
NJ-starting-late's job never was (walk w5's W5-a, by hand).  A column a false condition names is not said again by
its pair.  Said as "its arms write only rows the selects their keys come from pick, and none can pick the row:
lockJobsForFinisher@900, its rows handed in by ... (for 735) asks ...".  The check reads what is at hand (`_at_hand`,
I-4's try's way): it decides whether the mover's logs are asked at all, and a select's clock condition asked that
column's writes otherwise (two stuck cases gained an ask).  A condition tree is still read for the window only -- a
premise for a select of another function: its list is not kept past the window's start.  A refused mover's callees
stay movers of their own: FinisherThr.run's 761 reaches archiveJob, whose killEventServiceConsumers writes other jobs
'failed' whatever their state (W5-a), and is listed on its own.

*Shows:* said ("by key -- ...; its logs are not asked: a run not found would not rule it out (...)", "ran -- ...; ran: a
run of the key in [...] between ... and ..., and L1 names another mover: followed on its own, which way its passes in the
stay went", "==== n of k: mover <owner>, which moved it on" and "mover <owner>" per branch, "no pass of <func> with the
key in the stay (...): its runs fall outside it, so it did not take the row there", "asks unanswered -- ...; N ask(s) of its logs
not in the records (...)", "did not run", "no run found", "not searched", "prints nothing"); result.json's movers'
`verdict` and `premises`; "did not run" is not counted among "not ruled out".
*Revisit:* a stay longer than six hours asked whole; the logs narrowed by the callers' processes; a daemon's
executions glued into one run under the key's token, its start and end lines not asked (MJ-transferring-stuck's
datasetManager, three executions on aipanda094: todo 2026-11-13 17:24).

### K18. "Could have" needs every term known true

`_statement_true` takes a statement as surely returning the row only where each term is known true; never for a
statement that asks rows by a run-time value (the map's `keys`) or a term on a status history.  (A column holding
NULL is never true either -- SQL's NULL fails every comparison but `IS NULL` -- and `_leaf` says so: that is a
refusal, not a limit.)

*Shows:* said: such a mover is `undecided` or `by key`, not `could have`.
*Revisit:* status-history terms with the column values over the window (the map's (b)).

### K43. A -late question whose value has several stays needs `--since`

L1 asked the first stay of the value; a value can come back many times (a task between pending and running), and a
case picks one stay -- the case set's rule, the longest stay begun in the 5.5 hours before its SQL -- so 5 of pin m's
17 -late cases were answered about another stay (MT-exhausted-late: the 240 h from 10-19 for the 1.7 h of 10-29;
MT-defined-late's stay is the 65th of 71).  `--since` names the stay by the time_extended of the row that begins it
(`rerun._stay_of`; tmaeno: "OK", 10-31, and not to pick up every pending <-> running bounce).
*Shows:* a stop at L1 that names the stays (how many; the first, the last, the longest) where the value has more than
one and no stay is named.  The cases carry it once the harness writes `question.since` and fieldtest hands it on.
*Revisit:* when a question means every stay, or the longest, rather than one the case names.

*Changed (P187, 2026-12-01, the harness's note on its AT case, delegated design):* the default question (who wrote the
value) took, at H2, the first statuslog row of the observed value, and `--since` was refused without `--late`.  So on
a value with several stays it answered the first, saying its time, with no way to name another -- though it asks why
the row holds the value, which, where the row still holds it, is the last stay (the harness's two pin d MTE cases
with several stays: both hold it in the last, and read the first).  A value held beside the status (oldStatus) was
read over the last stretch only.  Now `--since` names the default question's stay too (refused with `--stuck`), by
K43's rule; with none, the one stay, or of several the one the row holds now -- the statuslog's last row begins it --
said ("the stay of <v> the row holds now, the last of the statuslog's N stays: ...; --since names another"); else a
stop naming the stays, as -late's.  A held value is read over the rows up to the one `--since` names (`_rows_to`).
Measured: none of x5n's 69 runs reaches it (its 16 default questions ask attributes, none a status, none with
--since).  The harness's pin d MTE pair (their T138 job lines, x105d), single runs: on tree-QX105E (74a5572) both
read the first stay (10-11, 10-12) and stop at H3; on tree-QX105F (this) each takes the stay the row holds now, said
(2 and 3 stays), and stops at H2 on 6 asks each of the logs at that stay's row, not in the records.

*Changed (P187 (b), 2026-12-01, the harness's AT oldStatus run on P187):* an attribute no history holds (oldStatus is
none: the history holds attemptnr and reason beside JediTaskSpec.status) takes K37's path, whose rows and lifetimes
end at when the rows file read the value -- with --since too, so 304 of the run's 901 asks were after the row it
named (up to the fetch).  Now the default question's subject with --since is read at that row (`_read_at`): P142
leaves out the statuslog rows after it, the lifetimes end there, and H2 says "the value <v> asked as held at <since>
(--since): written by then, so no row or run after it is read for it".  Not for --late, whose --since begins a stay.
Measured: none of the 69 reaches it (no default question passes --since); the harness's AT run is its case.

### K48. L3 counts the rows held ahead at the move, some of their terms as they are now

L3 (`Rerun.ordered`) reads a value that moved on late because the statement that took the row returns only the first
rows of one of its orders.  It counted the rows that pass the call's WHERE now (GroupsNow), grouped by the other
order's columns with the key left out, so a late case got today's rows, not the ones it lost to, and an order of the
key alone ('pandaid asc', MJ-activated-late) left no column and stopped.  Now (tmaeno: "OK", 11-01):
- the order, one rule: its items before the key group the rows, the key ranks them within a group, and the items
  after it decide nothing (the key is unique).  The key alone is one group.  An order without the key leaves its
  ties in an order the database picks: its own group is said, not counted ahead;
- late asks the rows that held the value at the move, the window's end: those whose last history row before it is
  the value (`parts.HeldAt`).  The call's terms on the subject go (the history's value stands for them); a term
  reading the subject with another column stops.  Terms on columns the history holds are read on that row; the
  others on the row as it is now (A1), and the END names them;
- the window's moves (`parts.MovedOn`) count, per group, those with a key ahead of the row's, under the same terms:
  the ones the history holds on the history row each left, the others on the row as it is now.  Before, the terms
  on columns the history does not hold were dropped there (MJ-activated-late's resource_type and RAM and disk
  terms), and the held ones were read on any row in the window;
- checks: the row itself is counted once, in its own group, or the run stops naming the terms read as now; an
  earliest entry within an hour of the lookback says the count is "at least";
- the ask carries the question's structure beside its SQL (K36).  Neither question has a db_read form:
  jobs_StatusLog is not on db_read's allowlist (panda-server asyncprocess/db_read/tables.py), and
  job/get_status_history takes keys, not a value and a site.  So the answers are a hand's SQL, or a fetch by the
  parts, until PanDA answers the structure.

The questions are asked under the order the call that took the row sorted by, not the statement's other order (the
analyzer handover's out/gm/qk-design.md, the section on L3's fix, step 1, tmaeno's OK 2026-11-15 17:27).  L3 counted under the
other: rows ahead under an order no call is shown to have used do not say why the row waited.  NJ-activated-late
(v88) was taken by a call sorting by getCriteriaForGlobalShares (gshare's rank, currentpriority desc, pandaid asc;
the call's 33 `:leave` binds) and counted under getCriteriaByAge's 'pandaid asc': 0 ahead at the move.  The live
MJ-activated-late counted 1866 ahead under 'pandaid asc', and a call sorting by the other took it.  Now:
- each question's name holds the order (`... at the move, under 'O', by ...`); the old names, without it, are read as
  the other order's;
- the other order is counted beside, where the rows file answers its questions, and never asked; an answer that does
  not hold (the row not once in its own group, a column missing) is said, not stopped on;
- no END: the run stops on the answers under the order that took the row, and with them on the count under it, which
  is not built (step 2: its run-time ranking -- getJobs' CASE by gshare -- is in the taking call's binds, and the END
  must show rows ahead at the move that had left, or the call's njobs).  The rows file's row holds neither gshare nor
  currentpriority on both L3 cases (the sort line prints "-> ?"), so step 2 reads the row's own group as the answer's
  group with n_self 1.

What stays:
- the order's columns are read as they are now (currentpriority, gshare); a term read as now that changed since
  the move (a time column) counts other rows than the call did;
- the window's moves are asked of the keys with a history row in the window under the held terms: a key whose rows
  there all differ from the row it left (its site changed at the move) is not counted;
- the lookback: 8 days before the move (`L3_LOOKBACK`: copyArchive.py:509-512 kills an activated job created more than
  7 days before; D's group waited up to 169.1 h).  A row that entered the value earlier is not counted;
- only the call that took the row is read: its WHERE, binds and order.  The calls that passed it over -- each picks
  its order by a draw (entity_module getSortingCriteria: by age about one in nine, else by gshare) and its binds
  from the pilot's request -- are not read;
- stuck does not reach L3: no call of a stuck row's statement is read (S1 asks the logs for the key, which a call that
  passed the row over does not print), and M2's "takes it" reads no first-rows statement in the five sets.  Its way
  in, and its count now from the row tables, are a design of their own (part B).

*Shows:* L3's two questions under their names "... held V at the move, under 'O', by the order's items before the
key" and "... left V in the window, under 'O', by the value it went to and the key"; "under 'O' (the call that took it
sorted by it)" and "(no call is shown to have sorted by it)"; beside, "at the move (T): N row(s) ahead of it (G in
groups ahead, K of its own group's M with a key ahead)", "read as now: ...", "-- at least: ...", or "not counted:
..."; the stop "a count of the rows ahead of it under 'O', the order the call that took it sorted by (KNOWN_ISSUES.md
K48: not built)".
*Revisit:* step 2, once the answers under the order that took the row are in a rows file; when a stuck case's
first-rows statement is read (part B); when the calls that passed the row over are read; when PanDA answers a history
held at a moment.

### K77. A selection waiting on other rows is read at their last move, by function, from the rows the file links

A mover's statement that selects the value can hold a term on other rows: prepareTasksToBeFinished_JEDI takes a task
only where `NOT EXISTS` a dataset of it with files left (3694 on pin d, 3696 on v88).  The map held such a term as
`other`, its text only, so the turn read nowhere: L2's judgement 1 said "held for the row at times not known" and sent
the mover to its callers, who print no key (U2, K55).  MT-running-late stopped there although its one job finished 19.7
s before the move.

Now (design H, the analyzer handover's out/gm/qk-design.md "H", tmaeno's OK 2026-11-15 13:27:03; `hop.py`,
`Rerun._hop_turn`, step O1 `Rerun.other_rows`): where the map structures the term (a condition node's `rows`: op,
`correlated` pairs, inner tree), its tested columns' writers (junctions) are followed up the reach graph to the nearest
functions that record the history of a class the rows file links to the row by a correlated column -- the carriers,
each with the values it records (archiveJob: cancelled, closed, failed, finished, merging; propagateResultToJEDI, which
writes the files' counts, is one call below).  The linked rows (`linked`) and their histories (`statuslogs`) say when
the last of them entered a carrier value; late, inside the stay and every linked row in one by the move: an END naming
that row, how long the mover took after it, and the next question -- the row's longest stay up to then, and its making
where it came after the stay began.  Stuck: rows not in a carrier value at the window's end stop the branch (K77),
named.  O1 is read before U1 where the mover's statement holds such a term; passes() reads it where no pass took the
row.  It assumes:

- *A carrier's values are its function's, not its arms'.*  archiveJob records merging too, and which of its arms
  write which counts (propagateResultToJEDI treats a merging job's files apart) is not read; a row entering merging
  can read as having moved on.  A row's entry into the value it holds at the end is read, not an earlier carrier value
  (a scout job merging, then finished by its merge job's end, entered finished).
- *The linked rows stand for the term's rows.*  The term counts a dataset's files; the rows file links the task's jobs.
  Which job held which file is not read, and a job holding none (a build job, a merge job) is counted with the rest.
- *A write of the term's columns comes with its carrier's transition.*  propagateResultToJEDI's update can be queued
  (`insert_to_query_pool`, async) and run later; the END names how long after the last transition the move came.
- *The term's other conditions are not read*: masterID, type and status of the inner rows hold as the selection needs.
- *Only `NOT EXISTS` is read*; `EXISTS` and `IN (SELECT ...)` are left as before.

*Shows:* "== O1 what other rows its selection waited on"; "H: ..." lines saying why it does not read (no carrier, no
linked rows or history, a linked row not moved on at the move -- MT-scouting-late's 5 running jobs: it moved by the
early count of finished scouts, another statement --, the term holding from the stay's start); the END "... moved it on
N s after ...'s NOT EXISTS term on ... began to hold at T: the last of the row's N C row(s) by ... -- next: ...";
stuck, the stop "... did not hold up to ..., the window's end: ... it waits on them".
*Why not further now:* the map holds no term's structure yet (its H-a, x13_cx/subq/design.md, awaiting tmaeno's OK),
nor the counts' writer in propagateResultToJEDI (a SET built from a dict's keys, same design); until both land H reads
nothing (the 4 live cases L2's judgement 1 sends to their callers print the same on dump x13a3Bd).  On a probe dump
that injects both: of the 8 live cases reaching 3694, MT-running-late STOP -> END, MT-scouting-late read and refused,
6 the same (their movers' passes are found, so S2 reads them first; a stuck case's term is not read there).  The
next question is named, not run; the rows a job's task and a task's parent need come by rows asks once the harness
reads their histories (its stage 1).
P25 (i) (the investigator's u3/u10; 2026-11-18): a count the taking selection groups (the map's AGC,
``RowAggregate`` COUNT of a column holding a value, on a guard's sources) is read in the same way.  Where the selection
that took the row printed it in the moving pass (A-5's ``TookBy``, its record), a guard in its row loop over such a count
that holds at the counts printed and fails at one fewer (the map's evaluator; a constant source's literal, a source of
the row's own status column its value in the stay) turned at the k-th of the counted rows: the rows file's linked rows
of a class with a history, made by the move, each at the first status under which an arm of the carriers' writers
writes the counted value -- the arm's path condition with its atoms on that status set to each candidate and its atoms
on the row's own columns from the row (the map's ``Branch.condition_atoms``; NULL is a value held), entries read
elsewhere left out, an entry false ruling the candidate out (``_counted_states``).  The rows that got it by the move
must be the printed k, else nothing is said; the arm's atoms left open are said as premises.  MT-scouting-late: sqlEA's
'5/10 finished for early avalanche', 3759 (``totFinished >= totJobs * minSuccessScouts / 10``) true at 5, false at 4,
the fifth scout job finished 109.8 s before the take.  *Premise:* the linked rows of the class stand for the counted
rows, one each (the counted DISTINCT items hold its key); the arithmetic needs the map's evaluator of codemap-xliv
f7bbf96 on (before it the guard reads unknown and nothing is said).
*Revisit:* when the map's H-a lands (the shape read here is its proposal); when EXISTS or IN terms are met; when a
next question is to be run in the same process.

*Changed (P14's first form, 2026-11-18, the investigator's u11 NT-scouting-late 4, delegated design):* where the END's
row was made inside the stay (the merge job JobGenerator made at 17:45:57), its birth and its life are said after the
END (`_waited_birth`).  Its birth: the runs of the map's INSERTs making a row of its class (``KeyFrom.new_row``:
insertNewJob, ppEventServiceJob, makeFakeCoJumbo) holding its key, over its creation less and plus EDGE on every
machine, each whole.  They are asked by the value linking it to the asked row first (the task's ID: the maker's mark
holds it, so the records the walk holds answer), then by its own key.  Its life: its history rows with their times
and machines.  NT-scouting-late: made by insertNewJob's run at 17:45:57,966 on aipanda089; pending 17:45:58 on 089 ...
finished 20:03:00 on 090.  Why its maker made it then (`_waited_trigger`): the maker's functions are the one holding
the INSERT's ``new_row_at`` (TaskBuffer.storeJobs) and those reaching it within two calls (JobGeneratorThread.runImpl);
its selections are read sites with wakers whose ``crosses_to`` reaches one of them and whose keys hold the linking
column (``_get_tasks_datasets_with_unprocessed_inputs@1872``, keyed by the task); their wakers' writes for the linking
value over the birth less EDGE are read as A2 reads them (`_waker_writes`, now A2's own), the last before the birth
said.  EDGE, not the stay: a maker that polls takes a row a waker wrote within its round, and the day-long stay asked
whole by the wakers' marks was 32 asks.  NT-scouting-late: 10 asks of the 10 minutes before 17:45:57; with them the
line should name updateUnmergedDatasets:1971's 'ready' at 17:44:56 on aipanda099.
*Premise:* a write the maker took is a waker write within EDGE before the birth; one older than its round is not read.

*Changed (P14 on H-4's row, 2026-11-19, the investigator's u12 NJ-merging-late 3, delegated design):* where H-4 reads
the run that moved a late value as marked by another object of the row's class, the row moved in that object's pass
and the stay waited on it: the unmerged job on its merge job's end.  U1 reads that object as the waited row above
(`Rerun._mark_row_life`): its row and history from the rows file's `rows_by_key[cls][key]` and
`statuslogs[cls]["by_key"][key]` (the harness's rows ask kind `row`, by the class's identity, the key the run's mark
printed); where they are not there, it asks them (place `row`, which codes no stop) and says so.  With its row made
inside the stay, its birth, life and maker's trigger are read by `_waited_birth`, the two rows linked by a column of
theirs holding another class's identity by a reference the schema declares (`_references_from`, `referencing`:
JobSpec.jediTaskID -> JediTaskSpec.jediTaskID), both holding the same value; of two such, the one whose column a
maker's run mark holds (insertNewJob's, not workQueue_ID).  Made before the stay, that is said.  Each object once.
*Premise:* the reading of `references` needs the map's TableRecord to carry them (codemap a3be2a5): querier-x's own
codemap drops the field and `referencing` reads none there, so only a tree with the map's models reads this.
The column the two rows share is compared on the rows file's own row as fetched (its `rows` section), not
`_row_of`, which keeps the key alone before the move.  With rnd11's answer (rows_by_key from fieldtest 02305d5's
rows.answered), NJ-merging-late says the merge job was made inside the stay, linked by JediTaskSpec.jediTaskID, its
history (pending 03:28:27 .. finished 05:05:13.904), and asks its birth (1) and its maker's selection's wakers' writes
over the 10 minutes before (8).

*Changed (P14 on a producer's rows, 2026-11-22, the investigator's u21 NJ-defined-late 10, delegated design;
qk-design.md, the P14 walk):* the job waited 21 hours at defined for its lib dataset, and no record says whether the
build job making it finished (Closer, then Activator) or failed (the downstream cancel).  L2 read activateJob as "no
run found" and went no further.  Two parts, read from the map's records alone.
- `Rerun._key_sites`: the read sites a mover's arm takes the row's key from, two hops up.  activateJob's 113 keys the
  job by peekJob@511's rows.  peekJob's PandaID comes, through param_ways, from updateInFilesReturnPandaIDs@1448's rows
  on the Activator's route.  A second-hop way counts only where it shares two calls or more with a way the arm's own
  parameter comes in by: the key goes into the rows' function and the object comes out on one caller's path.
  activateJob's job comes back from peekJobs at activator.py:74 (TaskBuffer.py:982).  archiveJob shares only
  TaskBuffer.py:982 with that way (another caller's peekJobs), so it was a false link and is dropped.
- `Rerun._producer_reads`: the site picks its rows by a column of another class (FileSpec.dispatchDBlock).  A linked
  row of that class holds a value the map writes as another object's field: doGenerateBuild 2132 writes
  `lib_file_spec.dataset`.  The rows holding that value are then asked as a collection (place `producer`, no stop).
  The where names that field (and, since P14b, the producer's constants).  When the answer is in `linked`, the other owners' rows are read, and of them only
  those holding the constants that tell the producer's object apart from the waiting row's copy (`_told_apart`: the
  same function writes type 'output' on lib_file_spec at 2071 and 'input' on runFileSpec at 2134).  The others are the
  other waiting jobs' copies and are counted.  For each owner (by the linked pair, FileSpec.PandaID -> JobSpec.PandaID), its state at the
  move is said, and its longest stay over the window becomes the next question, as O1 reads it.  An owner whose history
  is not there is asked as a row.
The value itself is not said, since a dataset name may hold a person's.  *Not read:* a second-hop key with no route
(a `rows` source), a field read from an object of another class, the build job's own reasons.  The collection ask
needs the harness's Tables fix before it can be planned (filesTable_ARCH's spellings).
Which arm wrote the linked row's value is not read.  Other arms write dispatchDBlock too (a dispatch block's), so the
line counts them and says that the field's arm wrote the value only as a premise ("if it wrote this one").  On the 46
cases plus NJ-merging-late, the line and its ask appear in the six cases where activateJob is a mover: NJ-defined-late,
NJ-holding-late, NJ-pending-late, NJ-starting-late, MJ-starting-late and NJ-merging-late.  Outside NJ-defined-late the
value is likely a dispatch block, so the answer is expected to hold no other job's row, and the line then says so.  No
END or STOP moved.
*Changed (the harness's reading, 2026-11-22):* the where first also named 2075's destinationDBlock, which the same
function writes from the same expression.  The harness pointed out that setupper rewrites an output file's
destinationDBlock to a sub dataset, so the AND could miss the producer's row and an empty answer would read as "no
producer".  The map's junctions agree: setup_destination and resetJob write FileSpec.destinationDBlock too.  The column
is dropped, not filtered on other writers (other functions write dataset as well, at births), and the producer's row is
told apart in the answer instead.  The harness also noted that a db_read over filesTable_ARCH by dataset may be
refused whole, together with the live table's rows.  It will split the live and archive tables in its next fieldtest
change; the querier's ask does not change.  The harness's other way in, through the JEDI file row's outPandaID, is not
built.  It rests on facts the querier reads from no map record today (the job file's JEDI ids copied from the lib
file, and insertNewJob setting outPandaID to the inserting job), and the dataset tie is expected to reach the same
build job.  It stays a second way if the dataset tie's answer is refused or holds no producer's row.
*Changed (P14b, 2026-11-24, the investigator's u25a NJ-defined-stuck 2, walk w23's B, delegated design):* the
producer reading ran only where late's S1 reads a mover by its key; a stuck stay's M2 reading at as_of said such a mover
"taken by its key, not read here" and went on, so NJ-defined-stuck, waiting at defined on its lib input, never came to
the build that writes it.  The same reading is said there now (one rule, the window apart): activateJob's key comes on
the Activator's route from updateInFilesReturnPandaIDs@1448's rows by FileSpec.dispatchDBlock, and the lib input's row
-- the one linked FileSpec row holding a dispatchDBlock -- holds the value doGenerateBuild writes as another FileSpec's
dataset.  The walk found the lib row's jediTaskID is not the job's: the ask is by the value, as it was, never by the
task.  The ask also names, as equality terms, the constants that tell the producer's row apart from the waiting rows'
copies (`_told_apart`: type 'output'): a dataset every consumer's input names holds a row per consumer, and the
harness's fetch is cut at a cap (rr1's 1000 rows of NJ-defined-late, the producer's row among them by chance).  Only
the producer's rows are read; on a narrowed answer the copies' count is not said.  Measured (x48, the 9 stuck cases whose M2 reading has a by-key
mover): NJ-defined-stuck and MJ-defined-stuck each gain the line and one producer rows ask (where dataset and type
'output'); the other 7 keep every line; no END or STOP moved.

*Changed (P14a, 2026-11-25, walk w23's A, the investigator's u28 NJ-merging-late 6, delegated design):* the END on a
run on a row its wakers wrote said how the write came in only where every way in is an endpoint's.  insertJobOutputReport's
report row comes by the pilot's request (pilot_api.py:763) or by the Finisher (finisher.py:118), so the END said
neither, and the stay's closeness to 24 h stood unexplained.  A way in that is no request is now read by the first
function on it that prints -- the entry's own, else the map's callers of it (Finisher.run at 198; update_job_output_report
prints nothing) -- as a waker at that line from windows.SLACK before the write to as long after (`_entry_ran`, by
`_waker_writes`): no run of it for the key, its runs all read, rules the way out; its asks are kept for a round, no
stop.  Where every way left is a request's, the END says an outside request made the row and says the stay as the
sum of its times -- to the waited object's birth (P14's `_mark_born`), to the request's write, and the step to the
move -- so its length is those times', no time a rule reads (`_stay_sum`; through-requests-left, and
through-requests-stay where every way in was a request's already).  *Not read:* add_main.py:127's 24-hour test, which
reads the report's age, not the row's (walk w23: not needed).  Measured on x65 (the map's 10b479f; 40 s cases, 17 d
cases and the side sets): NT-exhausted-late's END says its stay as a sum (11.1 h to the request's write + 8 s to the
move); NJ-merging-late (rnd16's rows) asks the Finisher's log around the write (one ask, kept for a records round),
its END unchanged until that is answered; no other line moves.

*Changed (P14d, 2026-11-25, rr8's answer to that ask):* rr8 found no line of the merge job in the Finisher's whole files
on 18 machines, and the END did not move: `_waker_writes` left the write at Finisher.run:198 unread, no row a run would
show it by (C), so no answer could rule the way out.  Such a write is now shown absent (`Rerun._absent_by_key_prints`)
where every way from its function's entry to it passes a print of the key -- a row whose holes the map says hold one of
the key's columns (the row's own, or its class's identity for another object's key), its absence counting
(`flow.passes_before`) -- and the key's records, read whole over the window, hold no record any row of the function
finds: Finisher.run prints the job's PandaID at 167 (and 193, 195, 202) on every way to 198.  It holds for every A2
reader, not P14a's alone.  Measured on x65 (the map's 10b479f) with rr8's records, 68 runs: NJ-merging-late's END now
says the Finisher's way ran for no such key around the write, so an outside request (v1/pilot/update_jobs_bulk) made the
row, and says its stay as a sum (22.4 h to the JobSpec's birth + 97 min to the request's write + 16 s to the move); no
other line moves.

*Changed (P124, 2026-11-25, the investigator's u30 W23, NT-staging-late 2, delegated design):* P45's endpoint part and
P14a counted as ways in only the ends of the waker's routes, the calls the reach record holds.  A call whose receiver's
class no reading places is on no route, and the map keeps it in the waker's function's `EnteredFrom.open`:
sendCommandTaskPanda (arms [4077]) is also called at DataCarousel.py:2886, `self.taskBufferIF.sendCommandTaskPanda`,
JEDI's own resume of a staged task.  So NT-staging-late's END said "the other way(s) in, TaskRefiner.py:430 ..., ran for
no such key around the write ..., so an outside request made the row".  Where the routes list the ways in (not a branch,
which has none), each open way of the waker's function is now a way in at its place, read as P14a reads the others
(`_entry_ran`): ruled out where its runs show no such key around the write (and said: "a way in the map leaves open");
else no outside request is said, and the END names the request's way and the open one with its state
(through-requests-or-open: its runs ran for the key around the write, or are not read), "which of them made the row is
not read (P124)".  An open way ruled out is not named.  Measured on x65 (the map's 10b479f) with rr8's, rr9's and rr10's
records, 68 runs: NT-staging-late's END no longer says an outside request made the row; it names the request's way
(v1/task/resume) and DataCarousel.py:2886, whose runs around the write are not read, and asks panda-DataCarousel.log
around it (one ask, kept for a records round).  NT-exhausted-late's END, which said "every way in is an endpoint's" for
its retry command, now says the same of v1/task/retry and the open way, with the same one ask: the map gives no argument
of that call, so nothing here says it hands no retry; a record of DataCarousel's log with no run of the key around the
write rules it out, and the END is the request's again.  No other line moves.

*Changed (P13, 2026-11-22, the investigator's u1 NJ-defined-late 9, walk w1's W1-a; the map's B2,
`CallReading.keys`):* the writer that would have activated the job is the Activator a Closer makes when the build job
closes, and the END named only the key's route.  `Rerun._key_makers` reads, at a key site's route
(`_key_sites`), what the route hands for the key: on activator.py:70, FileSpec.dispatchDBlock = `self.dataset.name`.
Where that is a field of `self` that one class of the call's file holds (the map's FieldFrom), the field is read to
its binding's parameter (`sources.field_ways`) and up its callers (`sources.param_ways`) to the calls that made the
object: `Activator(...)` at closer.py:150, AtlasAnalWatchDog.py:119 and ddm_handler.py:95 / 99.  A maker whose way
starts with the chain of a read site's route was handed an object that site's rows fill, and that route's own B2 keys
say what it picked the row by: queryDatasetWithMap by DatasetSpec.name = destination_data_block at closer.py:185, =
datasetName at AtlasAnalWatchDog.py:112, = self.dataset at ddm_handler.py:87, by DatasetSpec.vuid = self.vuid at 85.
The line says the writer reaches the row only where the Activator running it holds the row's dispatchDBlock as its
dataset, and names those makers.  The maker's ways that no read site's route starts are counted by the map's stop
(the place-less 'container' stops lane 2's H1 added).  The empty constant a select hands where it finds no row is
not counted.

*Changed (P13's rest, 2026-11-22, the map's Z / B2b in 628e5c0, `RouteKey.sources`):* what a maker's call hands as
a local name is read where the map reads it to a field of `self`.  closer.py:185's destination_data_block is one
element of the Closer's destination_data_blocks (its one source: `self_field`, step `[*]`, site_owner Closer);
`Rerun._key_held` reads that field's makers as `_makers_of` reads the Activator's (`_field_makers`: the field to its
binding's parameter, up its callers, the way's last call) and the maker's pick says ", where destination_data_block
is one element of Closer.destination_data_blocks, handed to the Closer at datasetManager.py:347 / 390,
adder_gen.py:586 / 593 / 618, Watcher.py:193, TaskBuffer.py:1162 and N way(s) the map stops (...) (Z)".  Every call
that made a Closer is named, an empty start's too (the list it builds is filled after); the ways the map stops are
counted.  A key with any other source, or with sources of more than one end, says nothing more; a key the mapping
handed holds not (`ROUTE_KEY_NO_ITEM`: closer.py's vuid) stays unread, as the map says its ways reach nothing on
that route.  *Not read:* which of those Closers ran for the job whose output is the lib dataset -- the runs of the
closing job's Adder are P14's producer line's; the line names the makers, not the one that ran.

*Changed (A and C, the r10 miss, 2026-11-19):* A2's and P14's reading of a waker's writes (`_waker_writes`) counted a
write only where a row prints on a path through its line alone (`implying_rows`).  updateUnmergedDatasets' 1971
(`varMap[":status"] = "ready"`) and 1973 ('done') have none: 1975 prints `str(varMap)` after the if/else.  (A) A
binding of a literal into a container, or to a name, is shown by a later row of the pass printing that container or
name, no rebinding between, its record holding `':status': 'ready'` (`_bound_shown`; not out of a loop).
NT-scouting-late's trigger line now names updateUnmergedDatasets:1971's 'ready' at 17:44:56 on aipanda099, where it
said "no waker of it wrote".  (C) Where no write is found and a waker's write prints no row a run could show it by
(`_showable`), that none was written is not said: the reading is not read (A2), not "none".  Where writes are found
but a waker's write is unshowable (`_waker_unshown`), a stuck A2s does not end on "no row its wakers wrote in the
window" (it stops, K55: NJ-transferring-stuck's updateEventRanges:578 and updateWorkers:1016, measure p69m), and a
late A2 END carries "the writes ... print no row ...: an earlier one of theirs is not ruled out" as a premise.

*Changed (P19, 2026-11-19, the investigator's u11 NT-scouting-late 3, MT-scouting-stuck 1; the map's ACC, codemap-xliv
2616f94, delegated design):* the carriers are read by function (a function recording the status reaches a writer of the
term's columns), so 'merging' counts among the values that move the term.  The END now says, column by column, under
which of those values the writers' accumulations move it (`_carried_values`): an increment of a counter write
(``Branch.accumulated``), its written atoms (``ConditionAtom.written``: propagateResultToJEDI's fileStatus, the
JediFileSpec.status it writes) set to each value the same owner's junction of that subject writes under the candidate,
read with `_entries_possible` (each subject's atoms take one value: a literal they name or one they do not; the linked
row's own columns fix its atoms, a fine-grained job's jobSubStatus 'fg_done' among them).  A run-time write is the
candidate where it is the status itself (the output files' ``jobSpec.jobStatus``), else read through both paths
(``fileSpec.status`` under ``== 'nooutput'``, which the accumulation's ``not in ('nooutput')`` refuses).
NT-scouting-late: "nFilesFinished by finished, not by cancelled, closed, failed, merging".  *Not read:* the term's
direction (which columns' increments make it hold: nFilesUsed's ``= 0`` clause too); nFilesFailed, which 'merging' may
move by an input file whose attempts ran out (the database's values) or an output file (the term's dataset type leaves
it out once the counted file's type is tied to the dataset's).  The reading of which row reached what when still uses
every recorded value.
*Changed (P19 on CDF-2's shape, 2026-11-22, the map's CDF-2):* a written atom's junction branches are those its
``filled_at`` names, the branches that fill its bind (4174's fileStatus: 3993 .. 4017), not every branch of the
junction (4162's 'notmerged' is another statement's).  A dump without the field reads every branch, as before.  A read
atom (``ConditionAtom.read``: a comparison of a value the pass reads from the database, 4153's attempt test on
JEDI_Dataset_Contents) is never placed on a row, even where it names a subject (JobSpec has an attemptNr too), and is
left open.  A value whose every moving path holds one is said with a premise for each: the path's entry holding the
atoms, as the path has it, so the premise points the right way.  The atom itself may sit under a `not`: 4153 counts a
'ready' file only where `not (maxAttempt > newAttemptNr and ...)`, that is, where its attempts are spent.  Then come
where its values are read (`_read_premises`): "nFilesFailed by failed, merging, not by finished; by merging only where
not (maxAttempt > newAttemptNr and ...) (read at ...)".  A premise every moving value has is the column's, said once
("each only where ..."): x18xs puts `not (oldFileStatus in ['cancelled'])` (read at 3960) on every accumulation.  A
column moving by every value with only such a premise gets no line, as before.  Measured on x18ts (no record carries
either field yet) as q19a: no output moved.

*Changed (P19's rest, 2026-11-22, walk w4's W4-a; the investigator's u24 P19):* the rows a term waits on are read by
the values that close it, not by every value the carriers record.  A NOT EXISTS term's compare closes as one side grows
(`hop.closing_columns`: `L > R`'s right side by the map's `ValueTerm.columns` -- nFilesToBeUsed > nFilesFinished +
nFilesFailed closes by nFilesFinished and nFilesFailed; `L < R`'s left); of its counted columns on that side, a value
closes it where it moves one with no premise but those every moving value there has (`not (oldFileStatus in
['cancelled'])`).  merging, failed, closed and cancelled move nFilesFailed only where the attempts ran out, so their rows
are waited on, the premise said ("... move the closing side ... only where ...: their rows are read as waited on"):
MT-scouting-stuck waits on 10 rows, its 8 merging scouts beside the 2 running (the hand: their counts close when their
merge job ends); NT-scouting-late's and NT-running-late's ENDs name the last row to reach finished.  A term with no
closing column read, or no value closing it, reads every value as before.  Not read yet: whether a carrier's arm
reaches the count writer's call under that call's condition (the map's L: archiveJob's 1764 runs under to_propagate,
whose False at 1759 / 1762 the map does not tie to the tests giving it -- asked as T's class).

*Changed (P79's first step, 2026-11-21, the investigator's u20 re-split of X, delegated design; tmaeno 2026-11-21: a
stage waiting on another PanDA object is a hop to that object's stay):* the count END (P25 (i)'s rest,
`h-count-turned`) now goes on to the row that brought the count, as the END on the rows it waited on does: its longest
stay from the question's stay start to when it reached the counted status (`hop.longest_stay` over its statuslog rows
in the rows file), with the site its history row gives at that stay's start (`hop.stay_site`, the job's
`computingSite`), as the next question; the site is said on the other END's next question too.  MT-scouting-late: the
scout job that brought the count to 5 held activated from 08:33:33 to 12:03:20 at BNL -- the investigator's hop to
MJ-activated-late.  NT-running-late and NT-scouting-late gain the site (UNIBE-LHEP, Vega).  Why a job held a status at
a site (the batch system, the site's queue) is outside PanDA and the next question is not run; MT-finishing-late,
MT-scouting-stuck and NT-finishing-late, which P79 also names, stop before such an END and are not moved.
*Changed (P79's second step, 2026-11-22, the harness's answer to to-harness-p79-next.txt):* each next question an
END (or a K77 stop) names is kept in result.json's `next` as a question of the harness's case files (`_note_next`,
`hop.next_question`): `{"question": {"kind": "late", "subject", "observed", "key", "since"}, "until", "site", "from"}`,
*since* the statuslog row that began the stay to the microsecond (its `time_extended`), *until* the first later row
holding another value; `stuck` where none does, with no *since* in the question (the harness's run.py refuses one on
a question that is not late) and the stay's start as `stay_from` beside it.  The harness makes a case of each
distinct question at a round (cases/h, production, on tmaeno's OK), one hop per round: the stay is read there, with
its own records, not inside this run (P79b, below: read inside it where the harness lays its rows).
*Changed (P79's third step, 2026-11-22, the investigator's u4 NT-finishing-late 4):* S5's legitimate wait (a
command's arm kept off while the list of the task's jobs held one not final, `rows`) goes on to the job that emptied
the list: of the jobs it waited on, the one reaching a final state last (the lowest PandaID of two), its longest
jobStatus stay from the start of the task's stay to then (its rows file `job_statuslog`), with the site and its birth
where inside the stay, said as `h-next-late` and kept in `next`.  The other jobs waited on stay questions of their own.
`hop.longest_stay` gave a ValueError on an empty history (a zip of no rows with one None); it returns None now.
*Changed (P79a, 2026-11-24, walk w22 on the investigator's u28 P79):* the next question went to the job that reached a
final state last, its stay cut to the task's (MT-finishing-late's running "from 23:48:12.584", the task's start, where
the job ran from 22:55:16), and in two cases to another job than the hand's (NT-scouting-late's merge job made at the
end, not the scout jobs whose running filled the wait).  Now, by S5's legitimate wait and by H's last row moved alike
(`Rerun._waited_row`, `hop.longest_overlap`), it goes to the waited row whose own stay overlapped the wait longest, said
from its own history (not cut), with its site and its birth where inside the wait, a line on the rows waited on (how
many, and the values their longest such stays held), and the row that reached the end last named too where it is
another.  A row's wait ends where it reached what the stay waited for (a job's final state; H's closing value), so a
stay after it counts for nothing.  Not read here: the hop's own reading (the job's mover, outside where every way in
is a pilot's request -- the map holds that -- and its passes, which needs the job's records): P79b.  Measured:
(x48, against the same files without it) five ENDs' next move and nothing else: MT-finishing-late's job
from 22:55:16 (was the task's 23:48:12), NT-finishing-late's from 13:08:19 (was 14:12:19), NT-aborting-late's from
07:36:24 (was 07:47:10), the same jobs, with the line on the rows waited on; NT-scouting-late's goes to a scout job's
running (11-13 21:10 to 11-14 17:44) and names the merge job as the last; NT-running-late adds the line.
*Changed (P79b, 2026-11-24, walk w22 on the investigator's u28 P79):* the hop is read when the case's output says the
waited row's own END, as its case would (the three hop jobs of walk w22 are the measured HJ cases).  Where the rows
file holds the rows the harness laid for a next question (`hops`: the question as `next` keeps it, `rows` as a case of
it has them, `records` its records, a directory or files as `--records` takes), `Rerun._read_on` walks it in the
same process by the same steps -- its arguments the question's, its records the hop's alone (the case's where the
entry names none: the door holds one record per ask, so the case's records beside the hop's could stop it on an ask
recorded in both), no hand, one level deeper (its own next is kept, not read) -- its lines set in under the step, its
asks joined to the case's, the line of an ask only the hop made naming the hop's question (asks.jsonl's `hop`,
`_asks_json`: the harness records it into the hop's records, which the hop's case and this walk both read), what it
found kept in the `next` entry's `read` (its rows asks there too) and said after the next (`h-next-read`: its END
lines, or where it stopped).  A next with no hop laid is said and kept as before: `next` stays
the harness's ask.  The case's own walks (`asked.made`, the summary) are its own after the hop's.  Not read here: a
killed job's running (the command's delivery by commandToPilot at the pilot's next report, walk w22's 4th): P79c.
And P104 on a late value (walk w22's 3rd need): where every pass of the mover before the one that moved the value on
left by an arm writing it and every way into the mover is a request to an endpoint (`_requests_of_entries`, as P104
reads a stuck value's), S3's END says the requests and that what they reported is the outside's
(`ran-in-every-pass-and-wrote-the-by-requests-late`).  Measured (x48, tree-QP79B3 against tree-QP79's runs; the hops
on copies of the rows with h3d's and h3s's rows and records laid, querier-measure/hops-sim): MT-finishing-late's and
NT-finishing-late's ENDs read on to their jobs' own ENDs, the hop's lines the HJ case's own run's line for line; the
four HJ cases' ENDs say v1/pilot/update_job; nothing else moves in the cases whose output says a kept value
(NJ-holding-late, NJ-starting-late and its rr1 rows, MJ-starting-late, MJ-running-stuck), nor, without hops (tree-QP79B,
whose walks reach no kept-value END), in the six P79a moved.
*Changed (P79d and P123's count, 2026-11-25, the investigator's u29 P122 and P123, walk w22's 2nd):* P79a's pick reached
S5's legitimate wait and H's last row moved, not H's stop where the term did not hold up to the window's end (K77):
MT-scouting-stuck's next went to the first open row, a merging job, where the hand's step is the two scout jobs running
4.6 h (the merging ones are step 1's).  The stop now goes on, as those ENDs do, to the open row whose own stay overlapped
the stay longest (`Rerun._waited_row`), said as a stuck question where that stay goes on and no end of it is known
(`h-next-waited-stuck`), the rows waited on counted as they stood at the window's end (*standing*: what holds the wait),
not by their longest stays.  The count's END (P25 (i), `_count_turn`) goes on the same way over the rows the count is
over, each row's wait ending where it got a counted status (MT-scouting-late's scouts activated); the row that brought
the count is the END's own, so no "last" is named (a counted status need not be final).  Not built: a next with no hop
laid leaves no ask beside result.json's `next` (P123's first half, MT-finishing-late and NT-finishing-late), which is
the harness's form; asked of the harness.  Measured (x65, tree-QP123 against cafce89's runs, 68 runs, rc 0):
MT-scouting-stuck's stop and MT-scouting-late's END move, their next alone.  MT-scouting-stuck's goes to a scout job
running since 09:20:07 (8 merging, 2 running, as they stood at the window's end), where it went to a merging job since
11:35:30; MT-scouting-late's to the scout activated longest, 08:33:33 to 12:07:13 (8 activated, 2 running), where it
went to the job that brought the count to 5.  No other line moves (P79d alone, tree-QP79D: MT-scouting-stuck alone).
*Changed (P123's first half, with P129, 2026-11-25, the investigator's u30 / u31 P123, W25 and P129, delegated design):*
an END's next question with no hop laid now leaves a rows ask beside result.json's `next` (`Rerun._ask_next_rows`): the
row of the question's object by its identity column, with its history, as P14's `row` ask, and the question it is for
(`hop`), place `hop` (no step stops for it), which the harness can lay as that question's hop for P79b to read on; the
next is said with "its row and history asked, to read on (P123)" (`h-next-asked`).  Only in the case's own walk: a hop
read one level deep keeps its next as before.  P14's producer reading (`_producer_owners`) went on to the longest stay
of the producer's row over the question's span, and a question read at one moment (a stuck window's end, its *since* the
moved) has no span: MJ-defined-stuck's build job, activated from 08:37:23 through the window's end, was said as "its
history holds no row" and kept no next (u31 W25: the hand's terminal reading was wrong, the job waited on is the build
job).  Now such a question goes on to the stay the row was in at that moment, as its own history has it
(`hop.next_question`): a late one to the first later row holding another value (`h-next-held`, "the stay it was in at
..."), else a stuck one.  P129: O1's term on another class's rows (@3696's NOT EXISTS on the task's datasets) that the
rows file links none of, which said "not read" and asked nothing, asks them as a statement's compare does
(`ask_linked`'s collection): the inner class's rows by the term's correlation (`via` the row's column to the inner one),
the row by its identity, place `linked` (`Rerun._ask_term_rows`), the line saying the pairs asked.  Measured (x65,
tree-QP123B against 50dbb72's runs, qe against qd, 72 runs, rc 0): eight cases move, no verdict. The next of
MT-scouting-late, MT-scouting-stuck (two), HT-running-late, MT-aborting-late and NJ-defined-late is said asked, each
leaving one rows ask of place hop; MJ-defined-stuck's and NJ-defined-stuck's producer next goes from "its history holds
no row" to the build job's stay it was in at the window's end (activated 08:37:23 to 17:13:17, and 22:00:15 to 10:35:24
the next day), asked; HT-scouting-late's @3696 term names its rows asked (the ask L2's compare already left,
JediTaskSpec.jediTaskID -> JediDatasetSpec.jediTaskID, so its rows asks stay one). NJ-defined-late's next is a stay at
finished (its build job's, finished four days before the job was made), as before: its ask is one the harness may
decline. No other line moves.
*Changed (P83 (a), 2026-11-26, walk W4-d; the investigator's u4 NR-J-7424203630-gshare 3; delegated design):* a value
whose writers copy another object's column was read on the row alone: NR-J gshare's H2 named doGenerate:1301,
doGenerateBuild:1999 and doGeneratePrePro:2183 (`jobSpec.gshare = taskSpec.gshare`) and stopped (K37; the case has no
records), and why the job's task held 'User Analysis' was not asked.  Now, in H1, a writer whose value is one
parameter's attribute (the map's WriteFrom of role `value`: one source, a parameter, one step), where the same function
writes the row's column that references another class's identity (`_references_from`: JobSpec.jediTaskID, the task) off
the same parameter onto the same object (1233, 1985, 2167), is said to copy that class's column of the object the row
references -- the reference's value as the rows file fetched it, the object the row is tied to for its life (P14's
premise, `Rerun._fetched_row`) -- once per column and object, with its arms (`Rerun._copied_off`, `copy-of`); and the
question goes on to it as an asked one (asked JediTaskSpec.gshare of the task) through `_note_next`'s tail
(`Rerun._go_on`): read on where the rows file lays its hop (P79b), else the object's row asked as P123's (place `hop`).
W41 (an entry below): it goes on only after H2, where H2 chose the copying arm, left it among others or stopped.
A records tie (one parameter's ways, one object, the schema's reference), not a spelling; not in a read-on, nor for the
referencing column itself.  Not built: (b), what the read-on says of the birth arm's value (TaskRefinerBase.
extractCommon 501's get_initial_global_share: the task params' 'gshare' or a share's name, the map's WriteFrom ends);
and whether the harness lays a hop for an asked question is the harness's.  Measured: q83a (tree-QP83A; x65, the map's
10b479f; against ql with q82t laid over, 72 runs): three cases move, no END, no log ask -- NR-J gshare (doGenerate:1301,
doGenerateBuild:1999, doGeneratePrePro:2183 copy JediTaskSpec.gshare), NR-J cloud (doGenerate:1248, JediTaskSpec.cloud;
on rr1's rows too) and NR-J VO (1252, 1993, 2175, JediTaskSpec.vo) -- each with one rows ask more (place hop, the task's
row).  NR-J cloud's task row was asked already as P14's row ask (H3); it is asked again as the hop's, the harness
fetching one row twice.  An asked question on a task's gshare, run alone on NT-registered-late's rows (a probe of what
the read-on says), names extractCommon:501 in a pass writing the task's history row and stops at reassignShare:477
(K37), as the job's question does: the value's ways are (b)'s.
*Changed (P129's rest, 2026-11-27, the investigator's u32 Q4 and u36 HT-scouting-late 3; delegated design):* H read
a term's rows only from the rows file's `linked`, and where none was linked asked only the term's own correlated rows
(HT-scouting-late's JediDatasetSpec), not the rows that carry the term: @3696's NOT EXISTS on the task's datasets turns
as the task's jobs end (`hop.carriers`: archiveJob, finalizePendingJobs, killJob record JobSpec.jobStatus).  Its
held map ask said the map has no tie between a task and its jobs; that was wrong -- the dump's schema references
(TableRecord.references, `referencing`) hold JobSpec.jediTaskID -> JediTaskSpec.jediTaskID, and P83 (a) already read
them -- and is withdrawn.  Now, for each class whose history the term's carriers record, tied to the row by a column
the schema says references the row's identity in one step, where that identity is a column the term correlates on
(`Rerun._term_carrier_rows`): the rows file's `job_rows` and `job_statuslog` of its own row (task/get_job_rows' form,
the harness's rr13 answer for HT-scouting-late) are read as its linked JobSpec rows by that reference, with
`statuslogs['JobSpec']` keyed by the job's identity (`linked_jobs`, `task_jobs` the other way), the reading said; else
the rows are asked, a collection of the class by the reference, place `linked`.  The term's own rows are asked only
where neither form holds any carrier rows.  The carried values are read only on the rows made by the move: a row made
after it was not waited on (the reading still counts it as made later), and a task's 6384 jobs read whole took the
case from 60 s to 17 min.  Checked: HT-running-late on its rows with the linked JobSpec rows and their statuslog taken
out, job_rows and job_statuslog left, reads the same END, the reading line added (tree-QP128B loses the END there);
HT-scouting-late on rr13's rows reaches an END in H -- @3696's term held at 2026-11-13 23:13:43.442, when the last of
the task's 3 jobs made by the move finished, 38.2 s before prepare moved the task (6381 jobs made later not read) --
and goes on to the job whose merging stay overlapped the wait longest (70 s; tree-QP128B stops at U2 as before).
Measured (x65, tree-QP129 against q128b, 72 runs, rc 0): three cases move, no verdict -- HT-scouting-late,
MT-ready-stuck and NT-ready-stuck each say their @3696 (@3694 on pin d) term is carried by JobSpec's jobStatus and ask
the task's JobSpec rows (one rows ask more each); NT-exhausted-late and NT-staging-late move by the rounds' records
(rr12's r8, rr13's r7), as they do on 0fb5736.
*Changed (P83 (b), 2026-11-27, walk W4-d; the investigator's u4 NR-J-7424203630-gshare 3; delegated design):* P83
(a)'s read-on of a copied value read the other object's value over that object's life up to the rows file's fetch
(NR-J gshare's task: 2026-11-11 16:13:22 .. 2026-11-26 16:22:41), though the job copied it as the job was made; and a
birth arm whose value is a call's result with several ways (TaskRefinerBase.extractCommon 501's
get_initial_global_share) was named with its ways unread.  Now (b1): where every arm copying the column is a birth arm
(`birth_arm`), the read-on reads the value as read at the row's birth (`Rerun._made_at`, handed as `read_at`; the
read-on's `Rerun._read_at` gives it for its subject), and says so -- NR-J gshare's read-on window ends at the job's
creation, 2026-11-14 13:49:42, and reassignShare:477's two asks are cut to it.  (b2): in H1, a writer line whose value
the map gives with two ways or more, each with the lines choosing it (the WriteFrom of role `value`, its sources'
`chosen`), has each way read against the rows (`Rerun._computed_ways`): off where it is a constant with no steps other
than the value, or where a test choosing it reads the other way in the rows file's held columns
(`heldcol.not_reached`, on the routes through the arm's own call only: TaskCommando's caller hands None and leaves
RefinerUtils:136's test unread on every route).  The ways off and the ways left are said, each with its steps and,
where it is not the arm's own line, the call it comes by (doGenerate:1786's two getDatasetWithID_JEDI calls); a line
every way of which is off goes, said as "no candidate".  A constant with steps is not its literal (None.datasetName
is no None).  On the harness's getshares rows (runs 20261127-065605) NR-J gshare's extractCommon:501 has the task
params' 'gshare' (RefinerUtils:138 and getTaskParamsWithID_JEDI's rows: 136's test reads False, the task_params
holding none as fetched at 2026-11-26 16:22:41) and the constant 'Undefined' (792) off, the share leaf's name (796)
left; H2 still stops at reassignShare's P40b asks.  Not built: which leaf (P138, a map part: the leaves are bound at
reload_shares:262 to GlobalShares' defaults, not to get_shares' rows).  Measured (x65, the map's 10b479f): q83m
(tree-QP83B against q129, 72 runs, rc 0): three cases move, no verdict, no ask more or less -- NR-J gshare
(insertNewJob:3136), NR-J prodUserName (insertNewJob:3082: the constant None off, two calls and job.prodUserID left)
and MR-J destinationDBlock (doGenerate:1786: its two None constants read as literals); the other 69 say no P83 (b)
line.  With a constant with steps left (tree-QP83D, the three run again): MR-J destinationDBlock's line goes (no way
off, as on 5c1a861), NR-J gshare's 3136 None.leave_shares[*].name is left, NR-J prodUserName is as in q83m.
*Changed (P38 (ii), 2026-11-27, the investigator's u31 NR-T-53640847-mergeRamCount 1 and 2; delegated design):* H2
kept extractCommon:217 (JediTaskSpec.mergeRamCount, under 216's `'mergeRamCount' in taskParamMap`) on every
statuslog row of NR-T mergeRamCount and asked its logs by the bare key, though the task's params hold no such key --
the hand rules it out so.  The held map ask (the parameter's way to the task's params as a record) was not needed:
x65s's ParameterFrom takes extractCommon's taskParamMap to jedi_taskparams.taskparams, and 216's GuardFrom is there.
Now, in H1, a writer line a test decides, which reads the other way in the rows file's held columns
(`heldcol.not_reached` on the line itself, every route into its function read), goes, said with the test, where it
is, and when the section was fetched (`Rerun._arms_not_reached`, before P83 (b2)'s `_computed_ways`); a reading left
with no line goes.  The held columns are the task's params alone (`heldcol.HELD`), as fetched: a later write of them
is not read.  On NR-T mergeRamCount: 217 goes, H2 reads setScoutJobData_JEDI:1217 alone, 344 -> 163 asks.
Measured (x65, the map's 10b479f): q38ii (tree-QP38IIA, against qr136, 72 runs, rc 0): NR-T mergeRamCount alone
moves (its 217 line, 344 -> 163 asks), as its single run said; no other case says a P38 (ii) line.
*Changed (P140, P142, P144, P38's body, 2026-11-28, the investigator's u37 W29, W27, W28 and question 4; delegated
design):* four readings the hand does without, or does another way.
P140: the moving pass's turn was said as its run's first record -- reactivatePendingTasks_JEDI's 4663 'start' at
03:03:17,372, "the turn came 0:00:00 after it".  Its turn for the row is the run's first record holding the key, where
its mark holds none: 4735 at 03:06:37,930, 3 min 20 s after its list (`TurnSeen.turn`).  The list is still read up to
the run's first record.
P142: P40b asked reassignShare's 441 over the life with the runs made whole, and the first answer (the line on every
machine) kept 13 asks of the runs' records on NR-J gshare's task hop and 11 on the job's life.  The line's list decides,
so its own lines are asked (P107's form), cut to the life by the second, as a record holds its file's day.  On the
task's hop no line in the life lists the task, so reassignShare goes; on the job's life one does (11-15 00:24:25), said
with its time.  The statuslog rows written more than SLACK after the value was read (`_read_at`) are not asked: not
where it was written (78 of the 629 on the task's hop).  Not read: that this line prints another value ('Express
Analysis') and that the job was finished by then.  The map's must names tie the print's list to the row's key, not its
value hole to the value written, and no stage needs that now (held, need 0).
P144: where H2 placed the moving pass (P136), its list read before the stay in a stay its select takes, and the
mover's statements were surely false for the row all the stay to the move (L4's reading, `_false_stretches`), the late
question ends there (L5, `ListedBefore`), and its callers are not read: K55 is not needed.  HT-pending-late-p136 ends
on reactivate's pass from 03:03:17,372, @4695's `modificationTime<:timeLimit` false from .916 to the move at .930,
resting on K38's one arm, where U2 had stopped on pre_action asked by the key alone.
P38's body: where the statuslog rows' asks are not in the records, every arm is on history rows marking its runs by the
object's key, and the subject has no history, the life is asked by the marks in the rows' place
(`_placed_life(in_place=True)`).  When that is answered, the life is read run by run in the rows' place.  NR-T
mergeRamCount: 163 asks -> 1 (panda-JediDBProxy.log, every machine, the life, by setScoutJobData_JEDI's mark).
Measured (x65, the map's 10b479f): qu37 (tree-QU37A, against q38ii, 72 runs, rc 0): two cases move, as their single
runs said -- NR-J gshare's job life says reassignShare's one line in it, 11 -> 0 asks, the same K37 stop; NR-T
mergeRamCount asks the life by setScoutJobData_JEDI's mark, 163 -> 1.  P140 and P144 move none of the 72:
HT-pending-late-p136 (P136's hop case on rr13's rows, a single run) ends on L5.  Off the 72, NR-J gshare's task hop
on the harness's getshares rows loses reassignShare, then asks extractCommon:501's TaskRefiner log on 551 statuslog
rows by the bare key (P145: the walk w30 narrows them by the refine turn's list and writes; it waits on the map).
*Fixed (P81b's ask machine, 2026-11-28, the harness's rr15 check):* a stood write's pass was asked on the machine's
short name, which a timeline write (`TL.Write.machine`) keeps for the words; the log list names machines in full, so the
recorder would have read nothing.  It is asked on `TL.Write.host`, the machine as the write's record names it.
NT-toabort-late's L2 ask changes only its machine; NT-throttled-late's is answered by round 1's record of another ask,
whose file covers its window, so it is no longer asked.
*Changed (P148, 2026-11-28, the map's notice from lane 2's census of cc84351, the rule as the map confirmed it):* a
way's end was read as the value where the way's calls outside the corpus (the map's `HeldThrough`) make a new value of
it: a parameter end was read up its callers, a self field end as the field, a rows end as the column, through an
f-string, a `len()`, an operator.  A way now holds its end's value only where every through on it gives copy,
converted or decoded, or gives text from a call that makes the whole value a text (`json.dumps`, `str`): the text of
an f-string or of a `%` holds the value as one part.  A `+` joining sequences (`added`) is passed where the read takes
an element.  `sources.holds_its_end` says it once.  The three way makers stop such a way (`made-of-its-end`; a
constant there is a THROUGH one, as before), and so does `terms`, before its field, exception, truth and container
branches and its STOP-to-row overrides.  heldcol's routes end "made of the one read", `same_object` reaches no place
through it, and the readers that took a source as the value or as the object (rerun's, `agents.selections_of`) ask
it first.  A literal read as the value itself (`_cut_at`, `_store_literal`, `locks.lock_take`) has no step or
through on its way.
The f-string and the `%` are told by the through's call name: the map gives them `text` as it gives `str`.  P98's
store value hands its own step (`[*]` of `__setstate__`'s state) to `param_ways`, so the joined state is read as its
elements and "came in from outside the corpus" stays; but the padding container's element now goes to the
container's parts, which `_store_value_ways` does not read, so MR-J destinationDBlock loses "with the fill's own
part, a literal through an operator at JobSpec.py:1085" (not read: the fill's own part).
Measured (x72, the map's f16d2b3): qp148b (tree-QX72P148B: the way makers, heldcol, `same_object` and lane 2's rerun
readers; against qx72, 72 runs, rc 0): two move.  MR-J destinationDBlock loses that note.  NT-toabort-late moves by
rr15's round 6 alone: its P81b ask is answered (the turn's prints settle none of its guard names), as tree-QX72 gives
on the same records (v148t, a single run).  qp148c (tree-QX72P148C: + `terms`, `_cut_at`, `_guard_ends` and the
object and literal readers; against qp148b, 72 runs, rc 0): none moves.
*Changed (P87's rest, 2026-11-28, the investigator's u38 NR-J-7425287514-VO 3, walk w24, delegated design):* where
several row saves stood, the END said "which one this run took is not read" even where the map's routes decide it:
insertNewJob's in-place INSERT at 3200 stood beside its stored 3202 (run by bulk_insert_new_jobs:3732) because the
server API's way (job_api.py:742 -> TaskBuffer.py:455) runs 3200.  H2 now notes the call whose run recorded the row
where a shown arm's run is one of that call's runs at the row (`Possible.recorded`, as P34 reads it), and
`_row_saves_said` rules out a save whose statement the map rules out on every way into its function through that
call (`_out_through`: the read sites' CallReading chains through it, each in the KeyFrom's `out_on`, every route
placed).  NR-J VO's run came in through JobGenerator.py:845 (bulk_job_insert=True): 3200 is out on [TB 455, JG 845]
(shut at 455) and [JCM 3697, TB 510, JG 845] (no_late_bulk_exec False), so 3202's stored statement wrote the row.
A function with no read site whose calls the map read, or a run whose recording call H2 did not read, is said as
before.
Measured (x72, the map's f16d2b3): qp87 (tree-QX72P87, against qp148c, 72 runs, rc 0): NR-J-7425287514-VO alone
moves, its END as above; no ask changes.
*Changed (P58's querier part, 2026-11-28, the investigator's u4 NR-J-7424719827-prodUserName 2, walk w31, the map's
P58 part 1 = 5481a50, delegated design):* a way ending at an object the read takes an attribute off is said by the
object's last change of that attribute its way carries (the map's held changes, in order): a store, with where, the
call it was made in, its arm's tests (the junction branch at it) and what its own WriteFrom reads, and the row's
fill where those tests do not hold; or the row's fill alone (`rerun._object_way_said`).  `sources._ends_at` keeps the
read's steps on an object's way (lane 2's B2: they were dropped there).  NR-J prodUserName: "the object made at
task_complex_module.py:2130, its userName stored last at task_complex_module.py:2272 in the call at
task_complex_module.py:3360 where its arm ran (...), which reads the rows of _check_task_with_unprocessed_inputs@2263
(users.dn); else as its row filled it at task_complex_module.py:2131".  The arm's tests are said, not decided on the
rows (the task's label); a store's value is read from its WriteFrom at that line only.
*Changed (RG's reads, 2026-11-28, the map's 943c974):* an atom on a local whose rows are of whichever of two
statements ran (`ConditionAtom.reads`, `read` empty) is a read atom to `_entries_possible`, the accumulation count and
`_read_premises` (`_atom_reads`), the last saying a premise per site.
Measured (x77, the map's 5481a50): qx77r (tree-QX77R, RG alone, against qx77, 72 runs, rc 0): none moves; qx77p58
(tree-QX77P58, + P58's part, against qx77r): NR-J-7424719827-prodUserName alone moves, as above; no ask changes.
*Changed (P87s, 2026-11-28, the investigator's notes-u38 (b), NR-J-7424719827-prodUserName 2, delegated design):* the
call a run came in by was read only where H2 read a recording call for an arm no run shows (K67's `_recorded`); where
every arm is shown, as insertNewJob's in NR-J prodUserName, none was, so the END kept "which one this run took is not
read" and the value line said every caller's ways.  Where no recorder read names it, H2 now reads the call by the
service the run ran in, H-3's rule turned round (`_entered_by_service`): of the routes into the function (its read
sites' CallReading chains, every call placed, those that run nothing left out), those starting on the run's side --
pandajedi/'s code for a run in JEDI, any other for the other service's -- and their outermost call where they share
it.  insertNewJob's run in JEDI came in by JobGenerator.py:845.  The END's saves take it as P87's rest does, said
"(read by the service the run ran in)", and the value line reads a parameter of the arm's own function on the ways
of the routes through that call (`_routes_by`, `_on_routes`: the way's calls agree with a route as far as both go),
counting the others apart: insertNewJob's user loses job_api.py:742's ways and TaskBuffer.py:455's.
Measured (x79, the map's 5c2b2c5): qx79p87s (tree-QX79P87S, against qx79, 72 runs, rc 0): NR-J-7424719827-
prodUserName moves, its END "its row is written by job_complex_module.py::insertNewJob:3202 (...); ruled out on the
object's way: job_complex_module.py::insertNewJob:3200 (its write ruled out on every way through JobGenerator.py:845,
the call the run came in by (read by the service the run ran in))" and its value line keeping the ways through 845
(15 left out); NR-J-7425287514-VO's value line narrows by the 845 its recorder read named.  No ask changes.
*Changed (P61's writers, 2026-11-28, the map's RV-b part (3) = 6478f45):* the writers' filter behind S1's movers and H2
(`on_rows`) dropped off_row arms alone.  It now keeps an arm by the map's `models.writes_its_value`, read by getattr
(`_writes_its_value`): not off_row, not unchanged, and not a write back of what its row held, locked from the read with
nothing between.  MT-ready-stuck: _check_task_with_unprocessed_inputs keeps 2279 alone (2304 / 2344 write back the
status _read_task_with_unprocessed_inputs read FOR UPDATE NOWAIT) and is read as not having run (judgement 3);
TaskRefiner's runImpl loses its unchanged arms 220 / 257 / 317.  P61's stage still waits on the order the map reads
(BB-5).
Measured (x79): qx79p61 (tree-QX79P61, against qx79p87s, 72 runs, rc 0): 35 move, none in its last END / STOP
line.  _check_task_with_unprocessed_inputs, left with 2280 (pin d 2279), is read as not having run where it stood
before (by its logs, judgement 3, or its history, P1): in 26 cases the movers not ruled out go 181 -> 155.
TaskRefiner's runImpl loses its unchanged arms 220 / 257 / 317 wherever it is listed.  Three cases ask 4 more log
reads (HT-pending-late 2, HT-scouting-late 1, MT-aborting-late 1): the single arm's prints, asked as the P1 mover
reading asks them, with the history deciding meanwhile.  The other 141 asks files are the same.
*Changed (rr16's asks, 2026-11-28, the harness's check of d10c402's asks, delegated design):* P95's caller-judged
reading (`_caller_judged`) asked a callee's logs by the bare key whatever the callee prints, so a print that names no
object of the key's class was asked for nothing: HT-pending-late's getTypicalNumInput_JEDI, whose runs are marked
"vo= label= queue=" and whose 1046 prints "done -> {retMap}".  It now asks only where `key_finds_print` holds: the
callee's runs mark the identity of the key's class (`key_marks`), or the print's own line has a hole of it (the map's
prints of the callee, by line).  Where the class has no identity or the map holds no prints of the callee, it asks as
before.  S1 and the late absence reading (`_late_absence`) pass the question's class.
Measured (x79): qx79af (tree-QX79AF, against qx79p61, 72 runs, rc 0): 5 out.txt move and HT-pending-late-53640847's
asks, none in its last END / STOP line (counted again by the harness).  HT-pending-late-53640847 loses the bare-key ask
of panda-JediDBProxy.log over 22:27:53-22:58:02 (asks.jsonl 28 -> 27; 29 -> 28 with its rows ask).
MT-finishing-late, NT-finishing-late and NT-exhausted-late lose the window line said for getTypicalNumInput_JEDI's
print at 1045 / 1046.  NT-scouting-late and NJ-merging-late say their window (once per hop, window and machine) for
isValidMergeJob's print at 1991, whose runs are marked by PandaID, where getUserParameter's 3004 (holes
jobDefinitionID, jobsetID and the DN) said it first.  HT-scouting-late-53640847's asks file holds the same 28 asks in
another order; the other asks files are the same.
*Changed (P145's rows, 2026-11-28, walk w30, NR-J gshare 3, delegated design):* H2 asked an arm's logs at every
statuslog row its passes can write.  An arm on an object its callers' writes persist (K-4b's kept_hops) wrote at a row
only where one of those writes took the row, and they take it only in the states their terms on the history subject
hold.  `_rows_persisted` reads, per arm and row, `_persisted_false` at the state the statuslog held just before the
row (the stay the row ends; its new `state` argument) and leaves the row out for the arm where none of those writes
takes the row in that state.  The birth row, with no state before it, is read with the state "" and goes too: each
persisting write takes a row in a state, so none made it.  A row another arm can write stays in H2's rows.  The
reading asks and says nothing; H2 says, per arm, how many of its rows go and why.
Measured (x79): qx79p145 (tree-QX79P145G, against qx79p61, 72 runs, rc 0): 4 move, one in its last END line.
NR-T-53653646-userName and NR-T-53655760-userName: extractCommon:127 keeps 1 of its 6 rows, the 'defined' row whose
run is shown.  NR-T-53652263-ramCount and NR-T-53655760-ramCount: extractCommon:184 keeps 1 of its 6
(setScoutJobData_JEDI:1187 keeps all 6); NR-T-53655760-ramCount's END loses "or at an older row it may have written
at: 'registered'", the task's birth row.  No ask changes.  The tree measured counted the rows gone whole ("0
statuslog row(s)" where another arm kept them); the committed code counts per arm.  Run alone on
NR-T-53655760-ramCount and NR-T-53653646-userName (tree-QX79AFP145), only that line moves.  The walk's case,
NR-J-7424203630-gshare on the harness's getshares rows (11-27), run alone: extractCommon:501 keeps 1 of its 551 rows,
the 'defined' row ending the task's registered stay, and its asks go 551 -> 1; its last STOP (H2, K37) does not move.
*Changed (P61-order, 2026-11-28, walk w15-b (iv), NT-ready-late 2, the map's BB-5 = 30506bd, delegated design):* S3's
END ("selections-left-before-the-row") said where the row stood in the loop's order "is not read".  The map's
LoopTarget.order_draws reads the random draws deciding the order a loop walks its container in:
getTasksToBeProcessed_JEDI's 3297 walks the list _make_dicts_tasks_datasets_with_unprocessed_inputs makes in the order
the 2001 / 2010 shuffles and the 2024 randint draw.  `loop_order` reads them for the callee's loop (owner as
file::function, the loop's own line), and S3's END takes the kind "selections-left-before-the-row-drawn": where the row
stood in its order each call drew anew (the draws), and no record holds it.  Where the map reads no draws, the END
keeps its words (the old kind, so a record of it renders as before).
Measured (x81, the map's 0539df2): qx81b (tree-QX81B = tree-x81 + this and rr16's asks B, against qx81, 72 runs, rc 0):
NT-ready-late's last END moves by that phrase alone (also run alone, v81o).
*Changed (rr16's asks B, 2026-11-28, the harness's rr16 weighing of d10c402's asks, delegated design):* the record door
(`RecordedLogs._held`) answers an ask of every machine from other asks' records only where they settle it on every
machine, so one cut machine kept HT-pending-late's every-machine asks of panda-JediDBProxy.log whole, though the other
machines' records settle them.  `_get` now asks such an ask, settled on every machine the records name but one, of
that machine alone (`_unsettled_only`); its record lands beside the others, and `_held` answers the every-machine ask
from them all (`_settled` reads every record of the log).  Where two or more machines are left, the ask stays one of
every machine: an ask names one machine or every one, and an ask per machine would only add asks.  A machine holding no
file of the log counts as settled (`_holds_none`, taken out of `_held`).
Measured (x81): qx81b (against qx81, 72 runs, rc 0): HT-pending-late-53640847's 26 asks of panda-JediDBProxy.log and
HT-scouting-late-53640847's 28 are asked of the one cut machine instead of every machine; no out.txt line moves.  The
tree measured asked one machine each wherever machines were left, so NR-T-53640847-mergeRamCount's one ask became 9
(9 of 10 machines left).  The committed rule keeps it one ask of every machine: run alone (tree-QX81B2, v81b),
mergeRamCount's asks and out.txt are qx81's, and HT-pending-late's asks are qx81b's.  The other asks files are the same.
*Changed (P142's later half, 2026-11-29, the investigator's u38 W27, NR-J gshare 1, the map's SV = a72bab5, delegated
design):* P40 (b)'s element reading (`_element_listed`) said of a writer whose print lists the row's key among others
only that some line listed it ("which of them wrote the row is not read").  Where the same print holds the value the
arm writes to the asked column (a must name with `value` 'written' and no `why`), a listed line whose hole holds
another value than the one asked of is a run that did not write it; where every listed line is so, its logs searched
whole, the arm is put out ("element-listed-other-value").  reassignShare's 441 on NR-J gshare's job life printed
'Express Analysis', not the job's 'User Analysis'.  The hole's text is compared with its quotes stripped
(`which_ran.hole_values`' rule): an f-string prints a str bare.  A name on another line of the branch is not read.
Measured (x86, the map's 7a3f8c9): qx86b (tree-QX86B2 = tree-x86 + this and P149, against qx86, 72 runs, rc 0): 4
out.txt move, NR-J-7424203630-gshare's by this part (run alone on it, v86g, the same out.txt): reassignShare goes, and
H2 holds doGenerate:1301, doGenerateBuild:1999 and doGeneratePrePro:2183 able to write each of the job's 8 statuslog
rows, asking their logs.  Its last STOP moves from H2's K37 (1 of 5 not) to H2's 12 asks (asks 1 -> 13).  Open: the
generator arms, whose statement keys no row (no KeyFrom), are read as able to write every row.
*Changed (P149, 2026-11-29, the investigator's u38 W30, NT-toabort-late 10, the map's PB = 7789a0a, delegated design):*
P52's turn-prints reading (`_constant_by_turn_prints`) showed a place run only by its at_conditions, all true on the
pass, so a place under a test read elsewhere (`[at 580]`) was never shown; and it read nothing where two values keep
places not ruled out.  A place now runs too where a print of its turn's `leads` (every way on from it passes the place
before the turn ends) is in the pass, at_conditions tried first at every place.  Where values keep places, the one
whose shown place the test reads on gives its value (`which_ran.last_before_test`: no place of another value can run
after it and before the test, nor the test before it, the turn's loop and each loop around it gone round once).  P81b's
stood pass (`_stood_passes`) reads the guards at each test holding one of the write's calls, not once per name, and says
the calls on the side a settled test does not take did not run; where one call is left, it is the write's.
NT-toabort-late: goForward False at 761 / 792 / 822 (705, led by 700's 'brokerage failed ...'), readyToSubmitJob False
at 829 (630 led by 627; 818 off, 801 not printed): the write is 920's lockTask.  Not read: why brokerage failed (the
broker's own print, the gshare throttle).  constant_on_way (Bundle F) still goes round the innermost loop alone.
Measured (x86): qx86b (with P142's later half, above): the other 3 moves are this part's.  NT-toabort-late's stood-pass
line says the above, its last line the same.  NT-pending-late and NT-pending-stuck's JobGenerator branch (S3) shows a
guard false against each arm (goForward against 810, readyToSubmitJob against 903 / 905 / 907, the same readings), so
its STOP moves from "a guard the passes made false against every arm" to rule 21's "one guard against the nearest
arm(s)": two guards, readyToSubmitJob False because 818 did not run, which is not read as goForward's doing.  No hand
step of the investigator's u39 table reads that branch.  No ask moves but NR-J gshare's.
*Changed (P152, 2026-11-29, walk w33, u25a MT-ready-stuck 3, the map's TC = 7a3f8c9, delegated design):* P26's loop
cut reading (`_loop_cut_turns`) said a loop dropped the row's turns, under which conditions, not which disjunct held.
Each call holding a cut record is now read up to it (`_cut_disjuncts`).  A name the loop carries to the cut (the map's
`LoopTarget.carried`) is read by its value at the call's entry (the print of it before the loop) and by the turns
before the row's that printed each step's print (`prints.before`), the only turns that can take it down.  A name only
the call's parameter binds (every source of its GuardFrom the parameter) is read by its value printed, a `{str(N)}`
hole as the literal it spells where N's annotation names no str (the map's `ParameterFrom.declared`).  A disjunct of
another name is not read.  Where every other disjunct is false in every call, the carried one held
("cut-disjuncts-held").  Beside the cut turns, the mover's calls over the window that named the row but came to no turn
of it are read for their exit as S3 reads them (`_cut_left_calls`): `_left_calls` is handed the marks' lines at hand
(`held`), so nothing is asked.  MT-ready-stuck: maxNumJobs 250 to 300 at entry (3223, 3235), taken down only at 3493,
by the 1 to 58 turns before the row's that printed 3328; mergeUnThrottled printed None; the 13:50:45 call left the
loop by the break at 3529 (memory_exceed).  Not read: the jumbo item (`task_with_jumbo_map[jediTaskID]`), whose
putting turn's prints the map's JM is to give (`HeldChange.prints`), so the cut is not said held.  The steps' values
are printed nowhere: how much each turn took is not read.
Measured (x86): qx86c (tree-QX86E = tree-x86 + this, against qx86b, 72 runs, rc 0): 2 move, both in the last STOP
line's words.  MT-ready-stuck as above, its asks the same (the rows ask alone: the marks' lines are at hand, so S3's
exit ask is not made; a tree without held asked one).  NT-ready-stuck (pin s, no hand step in u39): 2 calls in 3 marks
from 07:36:55 to 08:02:00 came to no turn of the row, each left the loop by the break at 3531 (memory_exceed).  Its
disjuncts are not read and nothing is said of them: its 64 calls' records are the key's lines, without the entry print
of maxNumJobs (3225 / 3237); an ask by the call's mark would hold it, and no stage needs it yet.
*Changed (P153's querier part, 2026-11-29, the investigator's u39, NR-J prodUserName 2, delegated design):* a value
the map places at a dict's keys (a path ending `[key]`, its `heldfrom._KEY_STEP`) was read as a part of what a
subscript by a key takes (`_same_place` unknown), so insertNewJob's `user`, read at `[*][1]['user']` off TaskBuffer
476's `[[job, user, ...], {'origEsJob': ..., ...}]`, kept the kwargs dict's 8 keys as 8 constant-through ways.  A
subscript reads the value at its key, never a key, as the map's `sqlwrite._same_step` reads it: such a place is not on
the read's way.  Against `[*]` (a walk of a dict may take its keys) or a read's own `[key]`, unknown as before.  Left,
at the map: TaskBuffer 353's and task_complex_module 3534's container stops, from puts whose cycle value_stops have no
place (KS), and task_complex_module 3296's unknown stops, return_map read at `[*]` with its changes uncarried (UC).
Measured (x86): qx86e (tree-QX86F = tree-x86 + this, against qx86c, 72 runs, rc 0): 2 move, in the value line alone:
NR-J-7424719827-prodUserName and NR-J-7425287514-VO lose TaskBuffer 510's 8 constant-through ways.  No last line and no
ask moves.
*Changed (KW, 2026-11-29, the investigator's u33 / u38 HT-pending-late 3, the map's put_writes = x85 and KW-2 =
546f6d6, delegated design):* P132b's earlier-time arms (`_earlier_unwritten`) kept as a premise an arm whose key comes
in from selections that may return the row, though their rows reach it only through a put made past a recorded write
of the row.  `_put_unwritten` reads, for each read site the arm draws its key from (`_drawn_sites`): one whose
selection returns no row of the object at each moment of the stay (`_site_refuses`, split out of
`_selection_false`) is said so; else the puts of the turn whose key the site's rows bind (the map's `put_writes`, an
earlier write's statement keyed off the site) must each follow a write of the row on the object's table, on the put's
side of its row count (`EarlierWrite.ties`: `one`), recorded (`recorded_at`).  Of that write's arms, those no way
from which comes to the put go (KW-2's `EarlierWrite.arms`: `reaches` false, `shut_at`); the others are read on the
history (P1's `_history_shows_no_write`), together, else one by one.  Every arm shown: the arm did not write in the
stay ("earlier-arm-put").  An arm left: the earlier-time arm stays a premise, said with what was read and the arms
left ("earlier-arm-put-left", in "not-before-if-none-of-read").  HT-pending-late 3: retryTask_JEDI:5367 -- @4343's
rows put at 4529 only past 4487's write (4491's count one, recorded at 4514); arms 4434 / 4436 / 4440 / 4443 shut at
4528; 4446 left no history row in the stay; @4588 and @5471 refuse the row; left 4469 (`SET status=oldStatus`), which
the map's arms say reach the put (by its flags; by its values it does not: asked as KW-3 (a)).  Not read:
updateTask_JEDI:1441, whose statement keys the row by a parameter (no read site); asked as KW-3 (b).
Measured (x87): qx87k (tree-QX87K = tree-x87 + this, against qx87 = tree-x87 + b40d274, 72 runs, rc 0): 1 moves,
HT-pending-late, in its not-before line alone (what was read, the arm left 4469); its last line and its asks the same.
*Changed (W34, 2026-11-29, the investigator's u40 W34, NT-ready-stuck):* the record door (`recorded._Gathered`) kept
each log record once by (machine, the file as a record names it, offset), so one file two records name apart was
gathered twice: today's `panda-x.log`, read to when it was asked, and the next day's `panda-x.log-<date>.gz`, the
same file from the same start, its lines at the same offsets (NT-ready-stuck's r1 and r5: 8477 lines of 081's
panda-JediDBProxy.log, the same text at every offset both hold; files of other days holding the same offset differ).
A run then held a line twice, or a call's key line under the one name and its other lines under the other, and
`_left_calls`, ordering a call's lines by their place in their file, put the 08:04:20 call's key line outside it.
Now a file is gathered under the name first read for it where it is one file with it (`_first_name`: `_one_file` on
the same log): NT-ready-stuck's cut calls left by the memory break are 3 (07:36:55, 08:01:55, 08:04:20), and the
cut's disjuncts are read in its calls (maxNumJobs 250 to 300 at entry, mergeUnThrottled None).  Measured (x87):
w34s / w34q (tree-QX87W = tree-x87 + this on KW, against qx87ks / qx87kq): NT-pending-stuck and
NT-ready-stuck alone, the 2 of the 72 whose records hold one file under two names (every run's records scanned).
Both move; their asks the same.  NT-ready-stuck's last STOP line says the above.  NT-pending-stuck: a key line
held twice goes from reactivatePendingTasks_JEDI's run (its first record now its file's first), and
timeLimit=20 is read off 082's run beside 086's; its last line the same.
*Changed (P161 and walk w34 e, 2026-11-29, the investigator's u40 Q9 (b) / (c) and walk w34, delegated design):* two
readings of a mover's callers (U1 / U2) the hand closes without their records.  P161, a stuck stay's mover read by its
callers after its last pass (I-2, `_callers_after`): where P1 holds for its arms writing another value over the whole
stay (`_stay_history`: activateJob's 72 'activated', recorded at 136 where its write landed, no history row from the
stay's start to as_of), a caller branch that stops on what its records do not read -- no key printed, no log to hand,
asks not answered -- ends on that instead (`caller`, over `_caller`; "caller-closed-by-history"), its asks kept for the
asks file: the branch's question, whether the row moved through that caller, is closed; why the caller did not come
is another stage's (NJ-defined-stuck's build job, the investigator's walk w34 a-2).  A caller branch its records read
is as before; the else arm, writing the stay's own value, is not read.  Walk w34 e: of one mover's callers asked
before a move (kind `before`), where one branch's END ties the run that moved the row to its caller (`MOVE_READ`, or
a callees' pass into the mover on the moving run's machine within a second of it, `_reads_the_move`), the other
branches' stops are not needed ("caller-not-needed-the-move-read", branch kind `not-needed`): one run comes in by one
caller's way, and a move through another caller before it would show in the history first.  Their asks are kept.
Left at the map: resetDefinedJob's pair row 'can' (HR-a), pin d's activateJob recorder in a try after the commit
(HR-b), the Setupper plugin arms' and update_jobs's writes through TaskBuffer's proxy calls (HR-c, P162).
Measured (x87): qa41 (tree-QX87A2 = tree-x87 + this, against qu41 = tree-x87 + c5c64bf, every case on its
newest rows file, 69 runs, rc 0): 4 move, each asks file the same.  MJ-assigned-late STOP -> END (callers
1 / 2 / 5 not needed beside 4's 'run moved it'); NJ-merging-late stops on updateJobStatus alone (1.1.2 and
1.2 not needed); NJ-assigned-stuck and NJ-defined-stuck: activateJob's I-2 callers end on P1, NJ-assigned-stuck
stopping on datasetManager's loop cut alone, NJ-defined-stuck on update_jobs and the plugin arms (P162).
*Changed (P184, 2026-11-30, MJ-starting-late 1.1, the investigator's walk-w41 2 / walk-w43 3, delegated design):* walk
w34 e's fold read the move only off MOVE_READ's ENDs.  Two more read it now (`Rerun._reads_the_move`, `caller`):
P9's turns whose last went on to the call ("combination-turns-each-left-before-the-call", P182's "...-each-cycle-
turned"), where that turn is on the moving run's machine and its last line read at most windows.SLACK before the
run's first record (the turn's machine and last line now ride on "combination-until-the-last"); and a branch whose
U2X (B) set aside, positively, the pass that moved it on (`_moved_across`: a call across the send).  So killJobs
(hop 1 at 1190 / 1138), on the moving run's way, is not needed where main's branch reads the move: NJ-defined-late
(main's last turn from 05:16:26, on the machine where killJob ran at 05:16:36), NJ-pending-late (main:886 across the
send, set aside), and MJ-starting-late once P182's cycles are read.  The walk's own reading agrees: a killJobs pass
writing the row runs killJob, which prints the key first, or a keepUnmerged ES arm the rows' specialHandling rules
out, and killJob's key ask returned the moving pass alone.  Measured (x104): single runs on tree-QX104J (the map's x104
+ 312e92d + this) against g5m: NJ-defined-late and NJ-pending-late STOP -> END (killJobs "not needed: the pass that
moved the row is read in branch 2 with positive evidence"); MJ-starting-late STOP -> END on round rr23's records
(P182: 8 cycles on 7 machines from 08:34:07, each turned on the row's combination; killJobs folded).  k4m (with P185)
moves no other case by it.  On x104: END 58 -> 61, STOP 11 -> 8.
*Changed (P155 (a), 2026-11-29, the investigator's u40 NR-J gshare 1 and walk w34 d, delegated design):* H2 read an
arm writing the column as the row is made (P43's `birth_arm`: a value set on an object a birth then persists --
JobGenerator's doGenerate:1301, doGenerateBuild:1999 and doGeneratePrePro:2183 through storeJobs -> insertNewJob, and
insertNewJob's own 3136) as able to write each of the job's statuslog rows, so NR-J gshare asked their logs at all 8.
A birth writes as the row is made, never at a later row: such an arm is now kept on the statuslog's first row alone
(`births_at_birth`, "births-at-the-birth-row").  With one row left, H2 reads it alone (`_wrote_at`), where P87's rest
-- the call the run came in by, off the unshown arms' recorded runs or the run's service -- was not read: it is now
(`_note_entered`, shared with `_row_at`, read there off the records at hand, asking and saying nothing), so NR-J VO
and prodUserName keep insertNewJob:3200 ruled out on the object's way.  A birth arm P94 pins to its clock with no
row left near it -- getTasksToRefine_JEDI:1200, a task's modificationTime -- did not write the value: its birth row is
not at the value's time ("birth-clock-apart"; it was asked around the clock before).  Left (P155 (b), (c)):
insertNewJob:3136 is read false by its guard 3135 only where the job's gshare as the generator copied it (the task's
at the birth) is read; and the three generator arms, each copying the same taskSpec.gshare, need no telling apart.
NR-J prodUserName's insertNewJob:3085, which H2's scan walked and H3 ruled out (a copy of prodUserID, the rows
holding the two apart), is at the one row left the judge's kept arm beside 3082's shown one, and is not walked: K38's
single window is judged as before, and the scan alone walks an arm that may have written (P169, open).
Measured (x87): qe41 (tree-QX87E = tree-x87 + this, against qa41 = tree-x87 + P161 and walk w34 e, every case on its
newest rows file, 69 runs, rc 0): 10 move.  NR-J gshare's H2 asks 12 -> 3 (its birth row's), the STOP the same; NR-J
prodUserName's END the same arm, its "the other 1 arm(s) left excluded (2)" gone; NR-J VO's END the same, read at its
birth row.  getTasksToRefine_JEDI:1200 is ruled out at H2 in NT-pending-stuck and NR-T-53639338-modificationTime (it
was ruled out by K29 at the rows around its clock) and asked at its birth row alone in NR-T-53655760-modificationTime;
insertNewJob's clock arms (3053, 3074, 3076) are ruled out so in the sub-questions of MJ-assigned-stuck,
NJ-assigned-stuck, NJ-defined-stuck and NJ-transferring-stuck: one row fewer each, their stops the same.
*Changed (P166, 2026-11-29, the investigator's u41 Q9 (4), the JEDI side of P161, delegated design):* at a fork over
the movers -- S1's for a stuck stay, L2's for a late one -- a branch whose mover's arms writing another value left no
history row in the stay (S1's 'history' reason, P1's reading: every such arm records the row's history, and the
history holds none from the stay's start to its end) stopped like any other on what its passes' or callers' records do
not read.  Their question, whether the row moved through that mover, is closed by the history: such a branch's stop
is now an end on it ("mover-closed-by-history"), its stop said and its asks kept for the asks file.  The fork carries
S1's (or L2's) mover records (`Fork.movers`), since a hop's records replace the result's; one mover alone with P1
held is a fork of one, so that its stop is read so too.  A late fork's first branch, the mover that moved it, is
another question and is not closed so; a mover with no 'history' reason stops as before.  Why the mover did not come
is not read (the stage's, as P161's callers).
Measured (x87): qf41 (tree-QX87F2 = tree-x87 + this, but the late fork's guard for a stub Rerun with no result (a real
run has one), against qe41 = tree-x87 + P155 (a), every case on its newest rows file, 69 runs, rc 0): 7 move, the cases
the probes named, and 13 branches end so.  NT-scouting-late ends (branch 2, setScoutJobData_JEDI); NT-running-late stops
on 1 branch of 5, not 2 (3, post_process_tasks); MT-scouting-late on 1 of 4, not 2 (2, setScoutJobData_JEDI);
MT-scouting-stuck on 4 of 8, not 8 (3, 4, 7, 8); MT-ready-stuck on 1 of 4, not 4 (2, 3, 4); NT-ready-stuck on 1 of 3,
not 3 (2, 3); NT-pending-stuck on 1 of 2, not 2 (1, reactivatePendingTasks_JEDI).
*Changed (P166 (c), 2026-12-01, with P186, delegated design):* P166's branch line rebuilt P1's reading from a part of
its facts: "<mover>'s arm(s) ... writing another value wrote no row in the stay: each records the row's history (...)".
It dropped where the recorders write only where the value changed (and P186's calls taken together, "each" no longer
true of one call), and it said "wrote no row" where P1 read only that no row moved (P170: an arm writing a value known
at run time) -- 5 branch lines in 4 cases on x105 (NJ-transferring-stuck's process_job_report and updateJobStatus,
MT-aborting-late's getTasksToExecCommand_JEDI, one each in MT-scouting-stuck and MT-exhausted-stuck).  Now the branch
says P1's reading whole, as P1 said it: "<mover>: <P1's words>; what stopped its branch is not needed (<stop>)
(P166)".  No END or STOP moves by it; the branch lines' words do.
Measured: x5n (tree-QX105E = the map's x105 + 29f68de + P186 + this + P160 (u)) against x5m, 69 runs: the 30 P166
lines of 13 cases say P1's reading whole, those 5 "it moved no row in the stay"; no END or STOP line moves by it.
*Changed (P168, 2026-11-29, the investigator's u41 Q9 (4), NJ-merging-late 2, delegated design):* S4 walked the bindings
of the name a guard reads itself, and stopped at a value fetched from a select (updateJobStatus's `oldJobStatus =
res[3]` at 124: "a way on from oldJobStatus = res[3]"), though S3 had read the guard off the pass's print (194, "skip to
change from merging").  The map's GuardFrom reads the name back to the select's item: the rows of updateJobStatus@120,
`jobsactive4.jobstatus`.  Where every way of the name so ends at the question row's own history column -- a select in
the function itself, by the class's identity (the read site's keys: JobSpec.PandaID), its item the subject's column in a
table the class's rows live in (`parts.row_tables`) -- and each pass lies within the stay (the statuslog's row of the
value a second or more before it, none after it to a second past its end), the name holds the stay's value
(`_row_own_value`): the guard is read on it before any walk, and where that decides it false in every pass, the branch
ends on the stay's own value ("false-on-the-row-s-own-value").  A way ending at another table's column, another row's, a
carried or aggregated value, or a subject no history keeps, is walked as before.  The investigator's form (P1 for an arm
writing a run-time value) would not have closed the branch: arm 227 (`jobStatus = oldJobStatus`) has only TaskBuffer
683's 'can' pair, so P1 does not hold for updateJobStatus's arms.
Measured (x87): qg41 (tree-QX87G = tree-x87 + this, against qf41 = tree-x87 + P166, every case on its newest rows file,
69 runs, rc 0): 1 move, the probe's.  NJ-merging-late ends on branch 2: updateJobStatus's test at 192 is false in its
one pass on oldJobStatus, the row's own JobSpec.jobStatus read by its key at 120, and the stay held merging.
*Changed (P170 and P167 (d), 2026-11-29, walk w35 (the investigator's first P168 form; b-3), delegated design):* two
readings at the movers that the history closes.  (P170) P1 (`_history_shows_no_write`) read an arm writing a literal
other than the stay's value, where a call taken on every way records the row's history after it, a call recording
only a change among them.  An arm writing a value known at run time (`runtime(...)`, `passthrough(...)`:
updateUnmergedJobs 1236's passthrough, TaskCommando 181, getTasksToExecCommand_JEDI 4469, retryTask_JEDI 4988 / 5082 /
5354) left P1 unread, though a pass of it either writes the stay's own value, which moves nothing, or another, which
such a call records.  The question at a mover is whether the row moved, so `recorders(..., moved=True)` now counts
such an arm too.  Where some arm of the set is read only so, the reading is "history-shows-no-move" and S1 and L2 say
the mover "moved no row" (`_ruled_out_said`), not "did not run": its pass may have run, writing the stay's own value.
(P167 (d)) At a fork over the movers, a mover with no arm of its own (S2 has none to judge: K14) stopped though its
writes are only those of the writers its reach reaches.  Where one of those writers is the mover of another branch of
the fork that ended, was excluded or is not needed -- the branch that answers it -- and every other one is a mover S1
ruled out (did not run, refused, not reached, reaching no write, moved no row), no pass of it moved the row but
through them, and its branch is not needed ("mover-not-needed-its-writers-closed"), its stop said and its asks kept.
The walk's two folds are of this form: datasetManager main in NJ-transferring-stuck 1 (FinisherThr.run's END, the
same selection) and in NJ-assigned-stuck 2 (activateJob's branch, whose caller's END reads the same loop's turn).  A
mover whose writers S1 ruled out alone keeps its stop: that they did not run is what its own stop explains.  The
first build closed so getTasksToBeProcessed_JEDI in MT-ready-stuck 1 and NT-ready-stuck 1 (its one writer did not
run), turning both cases to END on the branch that holds the hand's stage 3; that was caught in the measure and not
committed.  No chain is read, so a writer reached two ways is one; a writer that is no mover of S1's, or one left
open, keeps the stop.  P168's end now says the value is the row's own "at the pass's select" (walk w35).
Measured (x87): qi41 (tree-QX87H3 = tree-x87 + this, against qg41 = tree-x87 + 452740d; 69 runs, rc 0): 41 move, 6 in
their END / STOP lines.  NJ-assigned-stuck STOP -> END (updateUnmergedJobs moved no row; datasetManager main not needed,
its loop-cut reading held by activateJob's branch 3.3, whose END reads the same loop's turn).  NJ-transferring-stuck
keeps its STOP, branch 1 (datasetManager main) not needed.  With P166, the history closes MT-exhausted-stuck 1
(TaskCommando 181 / 197) and MT-scouting-stuck 5 (TaskRefiner.runImpl); no hand stage sits on either (u41).
MT-paused-stuck's END forks its lone mover; NJ-merging-late's END takes P168's words.  In the other 35, L1 / S1 movers
whose run-time arms the history closes say "moved no row" (not-ruled-out counts fall: NT-scouting-late 10 -> 6), and
HT-pending-late's not-before line leaves no arm (4469 was left).  MT-ready-stuck and NT-ready-stuck stay STOP.  STOP
cases from 25 to 24.
*Changed (P183, 2026-11-30, the investigator's walk-w41 1, MT-scouting-stuck 2):* P167 (d) kept the stop of a mover
whose writers S1 ruled out alone, because that stop says why they did not run (P26's loop cut: the ready pair's
getTasksToBeProcessed_JEDI).  A stop that says nothing of the kind kept it too: MT-scouting-stuck's
getTasksToBeProcessed_JEDI stopped on S2's bare K14 (no arm of its own, no pass of it read as cutting the row's turns),
though its one writer, _check_task_with_unprocessed_inputs's 'tobroken' at 2280, did not run in the stay (S1,
judgement 3) -- the walk: it runs only in the task's turn, after 1944 prints the key, and 2276 prints the key before
it; neither line is in the stay's records.  Now such a stop (`_bare_no_arm_stop`, read through its step) closes on
S1's rulings alone; a loop cut keeps its stop as before.  Measured (x104): single runs on tree-QX104F (the map's x104
+ 6d95ca1 + this) against g5m (06f7a63): MT-scouting-stuck STOP -> END (its last stopped branch, 2, not needed);
MT-ready-stuck and NT-ready-stuck unchanged, their loop cuts kept.  In x4m the bare K14 stop is in MT-scouting-stuck 2
and NJ-transferring-stuck 1 alone, the latter closed by P167 (d) already.  END 58, STOP 11.
*Changed (P185, 2026-11-30, the investigator's walk-w43 4, MT-ready-stuck 3 / 6 and NT-ready-stuck 3 / 6, delegated
design):* P166 (b) and P167 (d) kept a mover branch's stop that says why its passes did not take the row (`PASSES_READ`:
P96's term false at each pass of its columns' prints; a loop cut, P26) as that branch's explanation, though the mover
moved nothing in the stay.  The walk: the hand's stages want an END saying both.  Now, at a fork over the movers, such
a branch ends ("mover-did-not-move-it-and-why") where the mover moved nothing: a mover with arms by P1 over the stay
(`_stay_history`: prepareTasksToBeFinished_JEDI's six arms, recorded at 4078 / 4080, no history row in the stay), one
with no arm where every writer its reach reaches was ruled out by S1 (getTasksToBeProcessed_JEDI's
_check_task_with_unprocessed_inputs, did not run).  The END carries the stop's reading as the why, its premises as said
there (P96: "at each of the N pass(es) ... between the passes nothing is read"; the cut over the key's records' span,
P159 (c) / (e) for the spans with no naming call), and that the rest of the stay is not read for why (the walk: NT's
one pass is at the stay's start, 22 hours before as_of).  Where P1 does not hold, or a writer is left open, the stop
stays; where a writer is another branch's that ended, the branch stays not needed as P167 (d) folds it -- that branch
holds the reading (NJ-assigned-stuck's datasetManager main beside activateJob's END on the same turn; a first build
ended it too, caught in the measure).  Measured (x104): k4m (the first form, tree-QX104K) against g5m, 69 runs, 10
changed, 7 END-changed: MT-ready-stuck and NT-ready-stuck STOP -> END, branches 1 and 3 each "did not move the row in
the stay -- ... -- and why its passes did not take it is read: ..."; NJ-assigned-stuck's answered main wrongly ended.
The second form's single runs (tree-QX104L = the map's x104 + 23538b0 + this): NJ-assigned-stuck as g5m, the ready
pair's ENDs with the span said.  On x104: END 61 -> 63, STOP 8 -> 6.
*Changed (P171, P172 and P173, 2026-11-29, the map's JM (x88), u25a MT-ready-stuck 3 / u41 NT-ready-stuck 3,
delegated design):* (P171) P152 read a loop cut's disjuncts on a carried name and on a parameter's printed value; one
on an item of a mapping was "not read": getTasksToBeProcessed_JEDI's `task_with_jumbo_map[jediTaskID] ==
JediTaskSpec.enum_useJumbo['pending']`, the mapping made empty and filled in
_make_dicts_tasks_datasets_with_unprocessed_inputs.  The map's JM gives what the item's value is read by: the cut's
GuardFrom for the mapping, its items `[['[jediTaskID]']]`, its source an empty `{}` filled by one store (1959 on pin
s, `task_with_jumbo_map[jedi_task_id] = use_jumbo`), whose turn prints its key and value before it
(`HeldChange.prints`: 1945).  `_put_items` reads, in each call up to its cut record, the prints whose key hole is the
row's key; where all of them say one value, every store of the row's item printed it before it, and the item held
it.  The disjunct is evaluated on it: false in each call is read so; a side no record gives is said "the rest not
read".  An item whose mapping has another source (steps, a call between, a store of another kind or with no print), a
call with no such print or with two values, or a run with no key is not read, as before.  The right side here is a
class attribute's literal, which no record of the map holds (the map's CA, asked 12:29): until it lands the jumbo
disjunct is said with its printed value and not decided.  (P172) 1945 is a `str.format` call, whose message the
querier's own shapes keep as one hole, so its lines were read by none; a statement whose own shapes are all hole now
takes them from the map's rows (`rows._rendered_shapes`: each `PrintRow` / `SkeletonLine` spells the message as an
f-string, `trace._format_pieces`).  (P173) That gave prepareTasksToBeFinished_JEDI's 3909 (`jediTaskID={jediTaskID}
status={taskSpec.status} useScout=... isPostScout=...`, printed once for each task of a pass's list) a shape, and its
lines of the pass's other tasks made `taskSpec.status` show several values in `stable_holes`, which then put none: the
guard `taskSpec.status == 'exhausted'` that had excluded 3964 / 4055 (NT-running-late 5) and six arms (MT-scouting-late
4) at step 5 went unread (qk91, caught before commit).  A record whose hole the map names the question's key column
by (its `columns` hold the class's key column) and holds another value than the key is another row's turn
(`which_ran.other_rows_turn`): it puts no hole about the row, nor a local where the print sits in a loop (a turn's).
A local printed out of any loop is the pass's whatever row the line names: setupper's 205 `PandaID:{tag_job.PandaID}
... took {reg_time.seconds}sec` names the batch's first job (a first build dropped it in MJ-defined-stuck and
NJ-defined-stuck, qm91).  A hole sharing its capture group (P126), a question whose key no such hole names, or no key
read, decides nothing.
Measured (x91): qm91 (tree-QX91J4 = tree-x91 + this before P173's loop clause, against qi91 = tree-x91 + edd9301; 69
runs, rc 0): 6 move, 2 in their STOP lines.  MT-ready-stuck 1 and NT-ready-stuck 1 say the jumbo disjunct's printed None
(in each of 32 and 64 calls), the rest not read (CA awaited).  NT-running-late 5 and MT-scouting-late 4 keep qi91's STOP
lines, pass 1's printed values now the key's turn's alone (totFinished, totJobs, useScout, isPostScout; nReadyFiles and
numMutable, another task's, no longer put).  MJ-defined-stuck and NJ-defined-stuck lost setupper 205's reg_time.seconds,
which the loop clause puts back: probes p173e-mds / p173e-nds on tree-QX91J6 (the commit's code) equal qi91.  END 45,
STOP 24, as qi91.
*Changed (P166 (b), 2026-11-29, a fix of P166, delegated design):* P166 closed by the mover's history (P1) every
branch of the movers' fork whose mover holds it, though P1 says only that the mover moved no row -- in a stuck case
always so, and never why.  It closed three branches whose stop had read why the passes did not take the row:
MT-scouting-stuck 4 (prepareTasksToBeFinished_JEDI's NOT EXISTS term false on the jobs the task waits on, K77, the
hand's stage 4), and MT-ready-stuck 3 / NT-ready-stuck 3 (the term false at every pass, P96, and the loop's cut of
the row's turns, P26).  A stop of those kinds (`PASSES_READ`: "h-rows-it-waits-on", "p96-false-at-every-pass",
"the-row-s-turns-cut", read through its steps' "at-step") is that branch's explanation and is not closed so; a stop
that read none (no run found, a key-less caller's runs not read, an arm S2 cannot judge) is closed as before.
Measured (x91): qp91 (tree-QX91N2 = tree-x91 + 3dfdde4 + this + P174, against qm91 = tree-x91 + 3dfdde4 before P173's
loop clause; 69 runs, rc 0): 5 move, 3 in their STOP lines, read apart.  This keeps the stops of MT-scouting-stuck 4,
MT-ready-stuck 3 and NT-ready-stuck 3 (their STOP lines name 4 of 8, 2 of 4 and 2 of 3 branches, were 3, 1 and 1); P174
moves MT-scouting-stuck's read-on; MJ-defined-stuck and NJ-defined-stuck are P173's loop clause, back as qi91.  END 45,
STOP 24.
*Changed (P174, 2026-11-29, the harness's rr18 check, MT-scouting-stuck, delegated design):* a hop's rows are fetched
after its asker's, and P79b read a stuck hop on them whole: its window ran to the hop rows' statuslog as_of, a month
after the question.  MT-scouting-stuck's running scout job, laid by rr17 on 11-29, was asked over 11-29 01:45 ..
07:45 (18 of its 24 asks) and its movers' statements were read at that fetch, though the job left running at 14:33
on 10-29, after the case's window ended at 13:58:52.  A stuck hop is now read at the asking run's window end
(`_cut_at` in `_read_on`): its statuslog's as_of is that moment and its later rows are dropped, the first of them
kept as `cut_after`.  Where the row's values were read after it left the value, they say nothing of the movers at
the moment, and S1 reads no statement there (`_read_at_as_of` says so).  Other readings of the row's values in such
a hop are not cut: a column the row's file holds is still its value at the fetch.  A late hop, whose window ends at
its own move, is read as before.
Measured (x91): qp91 (as P166 (b)'s): MT-scouting-stuck's read-on of its running scout job is read over 2026-10-29
09:10:07 .. 13:58:52 (it ran to 2026-11-29 07:45:37), says the movers' statements are not read at the moment (the values
read on 11-29, after holding at 14:33:11), and reads killJob and killUnusedEventServiceConsumers as not run on the cut
history; its asks 24 -> 20, all on 10-29 (the stay's-start asks fold into the stay's).  No other case's output moves by
it.
*Changed (P152's right side, 2026-11-29, the map's CA (x94), delegated design):* the jumbo disjunct of
getTasksToBeProcessed_JEDI's loop cut compares the item P171 reads (`task_with_jumbo_map[jediTaskID]`, printed None)
with a class constant's item, `JediTaskSpec.enum_useJumbo['pending']`, which was not read ("the rest not read").  The
map's CA gives a test reading a class constant off the class's name a GuardFrom: one container written in the class
body (its `site_owner` the class) and a constant at each key (`paths`), read at the test's `items`.  `class_items`
reads such a GuardFrom's items ('P' at JediTaskSpec.py:247), and `_cut_disjuncts` puts them beside P171's: the
disjunct is false in each call, and the cut reads the carried maxNumJobs as the one that held.  A GuardFrom with
another kind of source, a stop, a change, no site_owner or two constants at an item's path is not read.  The 64
GuardFroms CA adds for a class attribute read whole (one constant) were already read by S-3's one-literal reading.
Measured (x94): qb94 (tree-QX94E = tree-x94 + this, with P153 and P162) against qa94 (tree-QX94A = tree-x94 +
6bc1160) on 62 cases, and on rr18's 7 against qc94 (6bc1160 on rr18's records): MT-ready-stuck and NT-ready-stuck read
the jumbo disjunct false in each of their 32 and 64 calls, so the carried maxNumJobs held; their STOP lines keep
their branches.
*Changed (P153, 2026-11-29, the map's KS and UC (x94), delegated design):* the map's held_elements kept a container
made empty as a way beside its puts' values wherever a put's value held a stop, whatever the read took of it: NR-J
prodUserName's getTasksToBeProcessed_JEDI return_list (3536), read as `[*][1][*][0].userName`, kept 5 'container'
stop ways at JediTaskBuffer 272.  KS places each stop in the put's value (`KeyStop.paths`) and takes the read's steps
after the element step (`rest`); UC takes whether the way iterated the container (`iterated`).  `sources.held_elements`
hands both where the map's signature takes them, and every reader of element ways goes through it (`_elements`,
`_source_ties`, the element of an object's field); a map before x94 is called with the step alone.  NR-J
prodUserName's 5 container stops go.  Its 3 'unknown' stops at return_map (3296) stay: the build kept that way with
its element step taken (steps ['[*]']), which held_elements does not read, and its puts' values are uncarried (asked
of the map as UC2).
Measured (qb94, as P152's right side): NR-J prodUserName loses its 5 container stops (12 ways off the run's route
left out, was 15) and NR-J VO its 2 at TaskBuffer 510; no other case moves by it.
*Changed (P162, 2026-11-29, the investigator's u40 Q9 (b), NJ-defined-stuck; the map's HR-c (x94), delegated
design):* P1 reads a mover's history only for arms the map pairs with a history call after them in their pass.
Setupper's plugin arms set the job object they were handed (setup_source 557 / 505, setup_jumbo_jobs 1991 / 2048 /
2076, correct_lfn 1162 / 1242 / 1314, subscribe_dispatch_data_block 1105, each 'failed') and have no pair that
records them: the job reaches its row only through the writes persisting it, so NJ-defined-stuck's branches stopped
on their guards.  HR-c gives each persisting write's recorders (`KeptWrite.recorders`) and how Setupper.update_jobs
sorts the job into the TaskBuffer calls (`KeptHop.sorts`).  `recorders` (with *taken*), for an arm with no pair of
its own that records it and only kept or handed KeyFroms, reads their hops, none open: a hop none of whose sorts can
take the arm's literal (each test of the subject's column) is not reached (activate_jobs and waiting_jobs for
'failed'), nor a write whose `under` test is false on it (updateJobs' 667, updateJob, for 'failed'); every write
left must record the row as a pair of the arm's own would ('same', taken), else none is read.  The writes are said
("its value kept on the object it was handed, which only updateJobs:663 by setupper.py:224 ... persist ... (P162)"),
and P1 and P166 read the history as for any arm.  Not read: a value known at run time or None (setup_destination),
an arm whose object the map finds no use of (assign_dispatch_data_blocks 379), a value reaching updateJob, whose 713
is not taken on every way (update_jobs 174, 'assigned').
Measured (qb94, as P152's right side): 15 cases' L2 lines say such writers did not run (the adder's
handle_failed_job and parse_job_output_report, Setupper's plugin arms; NJ-pending-late's 'not ruled out' 15 -> 8
movers).  P166 now closes NJ-defined-stuck's branches 5, 8, 9 and 10 (STOP 7 -> 3 of 10; left: update_jobs 174
'assigned', assign_dispatch_data_blocks 379, setup_destination) and NJ-transferring-stuck's 4 and 5, the adder's
(STOP 5 -> 3 of 7; neither branch is a hand stage there, the Finisher's is).  END 45, STOP 24, as before.
*Changed (P157, 2026-11-29, u42 Q7 and walk w36, NJ-pending-late 5 / MJ-assigned-late 6, delegated design):* two
readings of a cyclic caller's turns that the hand reads and the querier did not ask.  (a) Beside M3(a)-2's "ran on the
row at its first pass to reach <statement> after its turn" (and its stuck stop), the caller's runs over the window:
its start print -- the first line every exit but an uncaught one is past (`start_print`, the map's ExitKeeps.before:
copyArchive main's 36 '== start ==') -- asked by its text on every machine; said are the last run to begin by the turn,
the one the moving pass is in, and those between, each printing no line of the key.  copyArchive runs one node at a
time, so its starts in time are its cycle.  (b) A late-side P117: L2 reads, for a mover with an arm whose caller's
statement handing it rows is not settled and sits in a loop every turn of which prints the row's combination
(killJob <- main@1190 in the rebro loop at 1109, pin d), the caller's turns on the row's combination over the stay,
by P9's reading in a context mode (`_combination_turns(context=True)`: the turns said and returned, no END, its asks
kept).  Both ask, where no record answers, and stop nothing.  The run's end print (1365) has no map fact (ExitKeeps
lists no fall-off exit) and is not asked.
Measured (x94): qd94 (tree-QX94G = tree-x94 + this but P174 (b)) against qb94 (69 cases; rr18's 7 on its
records): no END or STOP line moves.  (a) leaves one ask in NJ-pending-late (copyArchive.log, every machine, its
start print); (b) one in MJ-assigned-late (killJob <- main@1190, the loop's 8 prints) and likewise in
HJ-starting-late-7424482728 and NJ-starting-late.  Each is said once a record answers it.
*Changed (P159, 2026-11-29, u42 Q7, MT-ready-stuck 4 / NT-ready-stuck 7, delegated design):* S2 read a mover's records
of the key, and said nothing of the spans of the window with no call naming the row (MT-ready-stuck's
getTasksToBeProcessed_JEDI: calls naming the task at 08:25:48 and from 12:31:27, none between).  Each such span longer
than 20 min (before the first call, between two, after the last) is read for the mover's calls there: its start print
(`start_text`: 3224 'start label=') asked over the span on every machine, those under a mark of the calls that named
the row counted -- some ran and named no row of it (their selection returned none, unless a call left before printing
a row it got: not read), or none of that mark ran.  An unanswered ask is kept and stops nothing.
Measured (qd94, as P157's): MT-ready-stuck leaves 1 ask (2026-10-29 08:25:49 .. 12:31:07), NT-ready-stuck 2
(2026-11-15 03:44:29 .. 06:23:13, 08:21:46 .. 09:44:27), JediDBProxy on every machine; nothing else moves.
*Changed (P174 (b), 2026-11-29, a fix of P174, MT-scouting-stuck after rr18, delegated design):* P174 cut a stuck
hop's statuslog at its question's moment and stopped S1's statement reading where the row's values were read after
it left the value.  P25 (i)'s takes in the same hop (`_stuck_value_takes`) still read the time columns' writes from
the stay's start to that later reading, a month on: once rr18 answered the hop's asks, they asked the logs over
2026-10-29 09:10:07 .. 2026-11-29 07:45:36 (4 asks), and one short span more.  Such a hop's takes are now not read.
My slip in P174: the other reader of the reading moment was not checked; found by setting each ask's window beside
its case's before a round.
Measured: probe p174b-umssuck (x94 + this bundle, rows as qb94-umssuck's) against qb94: MT-scouting-stuck's 5 asks
go, with their two window lines and a note; nothing else moves.  No other case reads a cut hop (P174's measure).
*Changed (P153's last piece, 2026-11-29, the map's UC2 (x95), delegated design):* after KS and UC, NR-J
prodUserName kept 3 'unknown' stops at getTasksToBeProcessed_JEDI's return_map (3296 pin s): the build kept the
mapping made empty as a way beside its puts' values, with its element step taken, and nothing of those ways carries
a value the puts do not.  The map's UC2 marks such a source (`HeldSource.values_beside`: kept beside its puts'
values only for a key never put, no put unread at the join, the step iterating, no change past its puts), and
`_param_source_ways` gives it no way.  An unmarked source is read as before; a mapping filled by setdefault is left
unmarked by the map (its gap, not a part until a case meets one).
Measured: qe95 (tree-QX95A = the map's x95 + 7ae67d4 + this) against qd94 on 69 cases: NR-J prodUserName's 3 stops
go (ways off the run's route left out 12 -> 9); nothing else moves by it.  MT-scouting-stuck moves by the harness's
round rr19, not by this: its records give the server DBProxy's oldest file a start, so the 'not searched' lines go
and 5 movers are said as K19 (STOP 4 of 8, as before; against p174b-umssuck, its run with P174 (b) on rr18's
records).  END 45, STOP 24, asks 144.
*Changed (P174 (c), 2026-11-29, the investigator's u43 Q2, NJ-defined-stuck / MJ-defined-stuck, delegated design):*
a hop's rows are fetched after its asker's, so a hop whose stay ended after the asker's moment was read as late to
that end, and its asks ran past the case's as_of: NJ-defined-stuck's build job, moved at 2026-11-15 10:35:24 for a
question as of 10:17:38 (19 asks), and MJ-defined-stuck's one at 17:13:17, three hours past its 13:57:34.  Each ask
a hop leaves is now its asker's question's, up to the asker's moment (`_ask_by`): one over it is cut there, one
wholly after it is not asked, and a line under the hop says how many.  The hop's reading is not cut.  Reading it as
stuck at the moment (P174's cut) was tried and dropped: in NJ-defined-stuck the stuck S1 closes getJobs by its
history and stops on six asks, and the hop's L2 reading of why getJobs@2398 refused the build job -- the hand's
stage 11, the build job waited for a pilot -- went (asks 19 -> 29, MJ-defined-stuck 1 -> 22, all inside the
window, none for a stage).
Measured: p174d / p177e (tree-QX95E = the map's x95 + this bundle) against qe95 on the two cases whose laid hop
moved after their window's end (by qe95's result.json next; no other hop does): NJ-defined-stuck's 19 asks are cut
to its as_of (10:17:38), MJ-defined-stuck's one (17:13:17) is not asked; a note line each; no END or STOP line
moves.
*Changed (P177, 2026-11-29, the investigator's u43 Q1, NR-T assessmentTime 3, delegated design):* F-4's take read
the pass the records hold at the write's second (prepareTasksToBeFinished_JEDI's on one JEDI machine) and left the
machines whose logs the records lack unasked (the harness's reading of r10's 26 asks, 2026-11-19, MT-scouting-stuck):
the END rested on "another pass there then is not ruled out" with nothing to settle it.  Those asks -- the mover's
mark, the write's second with the slack, each machine the records lack -- are now kept, without a stop, and the line
says what is asked.
Measured (as P174 (c)'s): the two cases that said the line ask now -- MT-scouting-stuck 0 -> 7
(panda-JediDBProxy.log, one machine each, 2026-10-29 13:44:18 ..  14:04:18), NR-T-<task>-assessmentTime 0 -> 9 (the
same log, 2026-11-14 01:56:38 ..  02:16:38); no END or STOP line moves.  Asks 144 -> 159.
*Changed (P180, 2026-11-29, the investigator's u43 Q2, NT-scouting-late's Watcher.log, delegated design):* where the
history decides a mover did not write the row (S1's P90 reading and L2's `_late_absence`: no pass of it found, the
history holding no row of its write), its asks no record answers were still kept: they stopped nothing and served no
stage (NT-scouting-late asked Watcher.log over the rest of its window for a mover said "did not run" there).  They
are no longer kept.  A mover the logs said did not run keeps its asks, as before.  The two "not searched all the
window" lines name their logs sorted (they followed a set's order).
Measured: qf95 (tree-QX95G = the map's x95 + this) against qe95 and p177e (62a293a): NT-scouting-late 1 -> 0,
NJ-defined-stuck 19 -> 18 (its Watcher.log; the P174 (c) note line counts one cut, not two), HT-pending-late 28 -> 23
(throttleTask_JEDI, appendDatasets_JEDI, reactivateTask, setScoutJobData_JEDI and one more, each said "did not run"
by the history), HT-scouting-late 42 -> 38; no END or STOP line moves.  NJ-defined-stuck's Watcher.log ask at the
stay's start and killJob's two come from other readings and stay.  Asks 159 -> 140 with the harness's round rr20
(8 of the 11 asks of the five cases it answers).  END 45, STOP 24.
*Changed (Q1, 2026-11-30, the 12 STOPs with every hand stage ok, delegated design):* P1 read each arm by its line's
first junction branch (`AT.arms`).  A line the map gives several branches was read as its first:
getTasksToExecCommand_JEDI's 4442 has one per command's 'doing' value (aborting, finishing, paused, toincexec,
toreassign, toretry), and P1 read 'aborting'.  In MT-aborting-late's stay that is the held value, which the change-only
recorder (4508, under `actualNewStatus != taskStatus`) does not record, so P1 failed there, though every other value
the line writes is recorded.  Now P1 reads each branch of the line (`AT.arms(every=True)`, `recorders(arms=)`): one
writing the held literal moves nothing and is left out, its line said as moving no row (P170's wording); every other
must be recorded.  Other readers keep a line's first branch.
Measured: qq1 (tree-QX101Q1 = the map's x101 + this) against qx101 (x101 + 3ea19c8), 69 runs:
MT-aborting-late STOP -> END -- getTasksToExecCommand_JEDI's branch closed by P1 and P166, 4442's other branches
recorded at 4508.  END 46 -> 47, STOP 23 -> 22; no END becomes a STOP.  13 runs more move lines only: P1 said
beside a mover that ran (getTasksToExecCommand_JEDI, TaskCommando.runImpl), 'no run found' -> 'moved no row'
(NT-running-late's getTasksToExecCommand_JEDI, its not-ruled-out movers 9 -> 8), 'did not run' -> 'moved no row'
(MT-paused-stuck's doBasicPostProcess, whose 77 has a branch writing the held value).  NR-T userName's two are
P160 (r)'s.
*Changed (Q3, 2026-11-30, the 12 STOPs with every hand stage ok, the map's HP-5 answer 2, delegated design):* P1's
recorders read a history pair as recording an arm where its call runs on every way the arm writes (`taken`,
`writes_taken`), or on every way the value changed (`taken_if_changed`).  retryTask_JEDI's 5349 and 5358 have two
pairs, 5377 and 5391, neither of which runs on every way the value changed alone; the map says each covers the rest
with the other (`taken_if_changed_with`, its HR-f).  P1 failed on them, and the mover stayed 'no run found' (K19) in
every task case reaching it.  Now a pair whose `taken_if_changed_with` names calls each of which is a pair of the
arm's own -- the same caller, the arm's row ('same'), writing it on every way through or where it changed -- records
the arm where it changed, as `taken_if_changed` does (`_covered_with`).  A named call that is no pair of the arm's
does not count; a branch writing the held value is left out as Q1 says.
Measured: qgx (tree-QX101G = the map's x101 + this) against qq1 (x101 + fc7698b), 69 runs: retryTask_JEDI is ruled
out by P1 ('moved no row') in 10 runs -- NT-finishing-late, NT-running-late, NT-scouting-late, NT-exhausted-late,
NT-ready-late, NT-throttled-late, NT-ready-stuck, NT-exhausted-stuck, HT-pending-late, HT-scouting-late -- each with
one mover fewer not ruled out (the HT pair's 'asks unanswered' too).  No END or STOP line moves; the asks are the
same (one ask's reason in HT-scouting-late changes).
*Changed (P186, 2026-12-01, the map's taken_with (codemap-xlviii, x105), NJ-defined-stuck 6, delegated design):* P1's
recorders read no pair of setupper.update_jobs' 174 as recording it.  The job goes into update_jobs at 175, and each
way of 204's turn holding it persists it by one call only -- 207 and 210 under 205's `if`, 221 (through 213's fill
of new_update_jobs) in its `else` -- so none runs on every way alone, and the branch stayed open.  The map now says
so (`HistoryPair.taken_with`: 207 and 210 with [221], 221 with [207, 210]; `taken_tests` both sides of 205).  Now a
same pair whose `taken_with` names pairs of the arm's own -- the same caller, the arm's row, writing it on every way
through or where it changed, and the calls those name in turn, to the last -- records the arm with them
(`_covered_with`, shared with Q3's `taken_if_changed_with`, now read to the last for both); P1 says "one of them on
each way of the pass holding the object, the ways parting at <tests>".  One named call missing, or not recording,
leaves every pair of the group out.
Measured: b1-nds (tree-QX105B = the map's x105 + 29f68de + this) against x5m-nds: NJ-defined-stuck STOP (S1, branch 1,
update_jobs) -> END, asks the same.  x5n (tree-QX105E = this + P166 (c) + P160 (u)) against x5m (x105 + 29f68de), 69
runs: END 64 -> 65, STOP 5 -> 4; in 14 job and task cases S1 now rules out update_jobs by P1 ('did not run', one
mover fewer not ruled out); no other END or STOP line moves; the asks are the same.
*Changed (Q5, 2026-11-30, the map's HP-5 notice 3, NJ-transferring-stuck 7; delegated design):* P1 failed on
updateJobStatus's 227 (`jobStatus = oldJobStatus`), which has no recorder of its own: the map's `Branch.read_back`
ties it to the pass's read of the row at 120 by the row's key, not locked, nothing between.  A read-back writes what
its pass read.  In a stuck stay, the row ends it holding the observed value with no history row in it, so no stale
value a read-back may have written over a concurrent change stood: it moves nothing, locked or not.  P1 now reads
such an arm so in a stuck stay (`_reads_back_its_row`), says it apart ("227 write(s) back what its pass read of the
row, which in this stay is the held value (Q5)"), and keeps it out of the recorded arms; P166's and P161's lines
carry the clause.  Not in a late stay (a revert before the move is not excluded there).  The dumps' read-backs:
updateJobStatus 227 / 229 (unlocked), _check_task_with_unprocessed_inputs and updateTaskStatusByContFeeder_JEDI
(locked; P1 reads the junctions whole, not `on_rows`).  render's formatter now renders a field a record lacks as
empty: a result.json record made before a template gained a field (P113b's `kept` / `every`, this `back`) reads.
Measured: q5m (tree-QX102F = x102 + 4f775b0 + this) against bxm, 69 runs: NJ-transferring-stuck STOP -> END
(branch 7 by P1 and P166); NJ-defined-stuck and NJ-assigned-stuck gain the S1 line "updateJobStatus: moved no row".
With P113b / P113c's two: END 53 -> 56, STOP 16 -> 13 on x102.
*Changed (P160, 2026-11-29, the investigator's u40 Q10, NR-T userName 2, delegated design):* P58 said where a value's
ways end -- the rows of a read site (getTaskParamsWithID_JEDI@1410, JEDI_TaskParams: the task's params) -- and read
no further, while the hand asks whether the params' userName was the submitter's (insertTaskParamsPanda's mark
``userName={}``, compact_dn) or a production role's (its 3583 keeps the params' own).  Now each writer of that table
whose run mark has a hole the map ties to the subject (insertTaskParamsPanda's, to JediTaskSpec.userName) is asked by
the prints the map says name the written row by its key (the junctions' must_names and after_prints with row
'written': 3883 "add new params for jediTaskID=... with", 3754; not 3593's parent_tid), in its logs on every machine,
from the row's making less STUCK_SPAN to the pass that read the rows; its run's value in that hole is said beside the
row's: the same, or another.  An ask no record answers is kept, no stop.  A site whose tables hold the row's own
class (its own earlier values) is not read.  key_texts' shape check is `_key_text`, shared.
Measured: qg95 (tree-QX95H4 = the map's x95 + this, before the own-table narrowing) against qf95, and p160c
(tree-QX95H6, with it) on the 9 cases with P58 lines: the two NR-T userName cases ask 2 each (the server and JEDI
DBProxy logs, every machine); NR-J gshare's 3 lines from the narrowing's first form are gone; no END or STOP line
moves.  Asks 140 -> 144.
*Changed (P159 (c), 2026-11-29, the investigator's walk w37r; u42 Q7, MT-ready-stuck 4 / NT-ready-stuck 7, delegated
design):* P159 counted the mover's calls in a span with no call naming the row by its start print, under the marks of
the calls that did -- but getTasksToBeProcessed_JEDI's mark holds the call's time (``pid={} {}``, naive_utcnow at the
call), so no other call shares one, and the one it counted was the next naming call's own start, a second past the
span's end: the line said a call ran and named no row, which nothing showed.  The span is now read by the mover's
callers' runs: a caller reaching it within CALLER_MARK_DEPTH calls whose run mark holds holes the map ties to columns
the mover's selections of the row's class key on (``ReadSite.keys`` of the read sites it reaches that select the
class's rows by value: @1871's vo, cloud, workQueue_ID, prodSourceLabel, resource_type; not @2118's lockedBy, the
pid's) -- JobGenerator.start's 264 ``pid={} vo={} cloud={} queue={} ( id={} ) label={} resource_type={}`` -- is
asked over the span on every machine by its mark's text with the row's values (the longest run of consecutive such
holes: "( id=7 ) label=... resource_type=MCORE"); its lines holding the row's value in every such hole are counted
by machines and by the print they are (273 skipping, 293 locked by another, 309 throttled, 399 got N input tasks).
The row's values are the rows file's (``_rows_file_value``: its cell, else its ``after``), a premise.  An ask no
record answers is kept, no stop.  NT-scouted-late 3's mover (getTasksToBeFinished_JEDI) has no caller so marked:
nothing is said there.
*Changed (P178, 2026-11-29, the investigator's u43, HT-pending-late 3, route (b), delegated design):* of the arms P132b
leaves as premises (they may write an earlier time), one whose function marks its runs by the row's key
(updateTask_JEDI:1441, ``< jediTaskID={} >``) is asked by those marks over the stay on every machine of its logs:
where the records answer, every log searched all the window, and no run holds a line after the stay's start (the
pass that began it is P132's own reading), it did not write there -- said, and dropped from the premises.  A run
found, a log not searched whole, or an ask no record answers (kept) leaves it a premise; the data carousel's two mark
no run by the task's key and stay (the hand's own premise).
Measured: qh95 (tree-QX95K3 = the map's x95 + this with P160) against qg95 (P160 alone): MT-ready-stuck asks 1 -> 2
and NT-ready-stuck 1 -> 3 (panda-JobGenerator.log over each span, every machine, "( id=7 ) label=... resource_type=
MCORE"), the wrong P159 line gone from both; HT-pending-late 23 -> 24 (panda-JediDBProxy.log over the stay, every
machine, updateTask_JEDI's key marks); nothing else moves; no END or STOP kind moves.  Asks 144 -> 148, END 45,
STOP 24.  The runs' token / found_by / first are read by getattr since (a stub run in test_p26_a lacked them; real
runs hold them all).
*Changed (P176, 2026-11-29, the investigator's u43 Q1, NJ-defined-stuck 7, delegated design):* a write of the clock
that moves no status leaves no statuslog row, so H2 found no writer's pass and stopped (K38) on the modificationTime
getLibForWaitingRunJob_JEDI wrote, though Q3's P119 reading had found its caller AtlasAnalWatchDog.doForWaitingJobs's
run beginning at the value's second (10:03:55) and the other writers' asks over the window answered with no pass.  Q3
now keeps, per question, the caller runs P119 finds; where H2 leaves no arm and exactly one arm has a caller run
within CLOCKS_APART of the value's second, the question ends on that arm, with the premise that the run reached the
row (its turn on the row not read).  Two such arms, or none, stop as before (K38).
Measured: qi95 (tree-QX95L4 = the map's x95 + this) against qh95: NJ-defined-stuck alone moves -- its nested "what
wrote it" ends on getLibForWaitingRunJob_JEDI:2631 (its caller's run at 10:03:55), and its two lockJobsForReassign
term lines say so; its last line and asks unchanged.  The other cases with this stop (MJ-assigned-stuck,
NJ-assigned-stuck) are unchanged: no caller run there at the value's second.  Asks 148, END 45, STOP 24.
*Changed (P149 (b), 2026-11-29, the investigator's u43, NT-toabort-late 10, delegated design):* P149 read a place as
run in the pass's turn where a print of its turn's leads is in the pass, and said only the print's line ("700
printed, which leads to it"), while the hand's stage asks why: JobGenerator's 700 carries the broker's words.  The
lead print is now said with what the pass printed there (its first record the records hold, cut to 300
characters).
Measured: p149b (tree-QX95M = the map's x95 + this) on the three cases with the phrase (grep of qi95's 69) against
qi95: NT-toabort-late's line quotes 700 'brokerage failed for 1 input datasets when trying 1 datasets. throttle to
generate jobs due to gshare ... > 95% of target and task in class B.'; NT-pending-late and NT-pending-stuck quote
627 ('start to generate with VO=... queue=... resource_type=...') and 700 ('... no candidates.'); no END or STOP line
and no ask moves.
*Changed (P159 (c)'s edge, 2026-11-29, mine, delegated design):* P159 (c) counted the caller's lines within
CLOCKS_APART outside each span, while the span already stands CLOCKS_APART off the calls that named the row: a
line at its edge is the cycle of the next naming call, the slip P159 made with that call's own start.  It counts
lines strictly inside the span now.  Measured: p159f (tree-QX95N = the map's x95 + this) on MT-ready-stuck and
NT-ready-stuck against qi95: no line moves (their asks are not answered yet).
*Changed (P158, 2026-11-29, the investigator's u44 walk, NJ-pending-late 6, delegated design):* a late or stuck
mover read as not run (resetDefinedJob, 'did not run') had nothing said of why where its key comes from another
process: JobGenerator's pass calls Client.reassign_jobs at 895, which sends a request to job_api.reassign, whose
TaskBuffer.reassignJobs calls resetDefinedJob.  Beside P95 now, where the map's reach shows such a request (a call
``how='sent'``) within CALLER_MARK_DEPTH calls above the mover and the mover is reached by requests alone (the
topmost functions reaching it by no request are the endpoints), each caller of the sender whose run mark holds holes
tied to the row's class's columns (runImpl's ``<jediTaskID={} datasetID={}>``) is asked by that mark with the
row's values, every machine, 10 minutes either side of the row's making, and its lines are read by print: one that
comes only after its call toward the sender (``flow.passes_before``: 896 'exec {n} jobs with status=') says the call
ran, with what it printed; else its last prints are said (912 'submitted only ...').  Only where the row was made
inside the windows: such a mark holds the row's task, not the row, so the one run tied to the row is the pass that
made it (a first cut asked over the whole stay and added JobGenerator.log asks of 12-13 hours to NJ-assigned-stuck
and NJ-defined-stuck's hop, which could not say the row was handed).  Not read: whether the request held the row's
key -- the endpoint's mark ``reassign job_ids={}`` ties its hole to no column (the walk's second ask).  archiveJob,
which copyArchive's kill_jobs request reaches but the server's daemons call too, is not read so: a first cut read it
and asked copyArchive.log for no stage.
Measured: qj95 (tree-QX95O = the map's x95 + this, before the making window) against qi95: 69 runs, END 45 and
STOP 24 unchanged; it moved three (the other three moves are P149 (b)'s, qi95 being 6a4903d's).  With the making
window, re-run on those (p158d; p158h-nds on qj95-nds's rows file): asks 142 -> 144 --
NJ-pending-late's JobGenerator.log 07:27:56 .. 07:47:56 (the walk's first ask) and NJ-defined-stuck's hop over its
build job's making (21:50:12 .. 22:10:12; likely no stage, as that hop's other asks); NJ-assigned-stuck's is gone.
*Changed (ask roles, 2026-11-30, tmaeno's question which asks no stage needs; the investigator's u44 Q6 sort,
delegated design):* the asks file held every ask alike -- 148 in u44, of which the investigator's walk found 18
serving a stage.  Each ask now says what the reading that kept it did with it (``role``, ``ASK_ROLES``): ``stop`` --
the walk stopped on it; ``premise`` -- the reading made its claim and keeps the alternative the ask would rule out as
a premise (P178's arms); ``open`` -- a claim waits on its answer (the default); ``context`` -- the walk carries what
the ask reads as context and goes on without it: L2's other movers over the stay (``_late_absence``) and the
timeline's reads of the column's writes over the stay and as it began (``_timeline`` sets it for its whole reading)
-- judgement 3, tmaeno 2026-11-01: a late answer's context -- and P177's other machines once a pass is found (said
beside the pass).  The timeline's case rests on judgement 3, not on structure: the claims built on the timeline still
name those writes as premises ("where none of ... wrote").  An ask
kept twice takes the stronger role; a hop's asks keep the hop's.  No ask is dropped: the harness may put context
asks last.  Not told apart: an open ask at a stage the hand already has and a hop's -- that needs the hand's stage
table, which the querier does not hold.  The outcome's record is no test for it: NR-T assessmentTime's END holds no
P177 line though its 9 asks served, and HT-scouting-late's END holds a hop's asks though none serves.
Measured: qr4 (tree-QX100R4 = the map's x100 + this) against qk100 (x100 + 06aa053), both on rr21's records: 69
runs, no out.txt line moves, END 46 / STOP 23, every asks file the same but for its roles.  Of the 139 log asks:
context 60 (the timeline's writes 49, P177's other machines 7, L2's movers 4, 2 of them in hops), open 32, stop 47
(39 of them a hop's stop).  None of the asks u44's sort found serving and still asked (P160's 4, P159 (c)'s 3,
NJ-pending-late's P158 ask) is context; that sort's other serving asks were answered by rr21.  First cuts left
writes asks open: 15 of 49 with the role set around the timeline's arm loop only (qr100), 1 with the whole timeline
before L2's movers were context (qr3, HT-pending-late's retryTask_JEDI ask, which _late_absence keeps too).
*Changed (P160 (r), 2026-11-30, the investigator's u44 Q3, NR-T userName 2, delegated design):* P160 read the
writers of the read site's table (JEDI_TaskParams) by their prints naming the written row, and so asked only
insertTaskParamsPanda's resubmission prints (3754, 3883 after its 3881 UPDATE).  A new task's params are written
there by getTasksToRefine_JEDI's 1315, a copy of T_TASK.jedi_task_parameters, and insertTaskParamsPanda writes T_TASK
(3892), printing the row's key only at 3913 ("inserted new jediTaskID=...").  Now a writer of the site's tables whose
write copies another table's column (the map's SetFrom of that statement with a source of kind rows naming the
column; the map's answer to u44 ask 1) hands the question to that column's writers, read as the table's own are:
their run mark's hole tied to the subject, their prints naming the row they write in that table by its key (the map's
RI: 3913's after_prints, row written).  One hop; the copy keeping the row's key is said as a premise.  The other
writers are said by how the rows came: the table's own, and the copied column's.  A SetFrom is made only for a column
some guard reads: a copy of any other column is not seen.  3913's text ends at the key's hole, so it also holds for a
longer key with the same leading digits; the run's mark values are read off each line found.
Measured: qp101-ntu1 / -ntu2 (tree-QX101P2 = the map's x101 + this) against qx101s (x101 + 3ea19c8), the only cases
whose output holds a P160 line (both NR-T userName): asks 2 -> 4 each (3913 "inserted new jediTaskID=<key>" in
panda-DBProxy.log and panda-JediDBProxy.log, every machine, the window as before, role open); the copy's line said;
the other writers 4 -> 3 + 3 (getTasksToRefine_JEDI, the copier, no longer among them); no END or STOP line moves.
*Changed (P160 (s), 2026-11-30, the investigator's walk-w43 4, NR-T userName 2, delegated design):* P160 asked its
writers' prints naming the row's key through the door's run reading: a line found was made whole by its mark, and the
rest of the run, not recorded, was asked.  The records' r2 holds the 3913 line of each NR-T userName case (server
DBProxy, one line), but not the 20 minutes of its run before it, so P160 said "its runs asked ...: not in the records
yet" and kept a 20-minute ask of one machine (role open) -- for nothing it reads: each record is read for its mark's
hole alone.  Now those prints are asked as lines alone (the door's P107, `_records_asked(..., lines=True)`), each line
read for its mark.  The ask's record key is the same (an Ask's canonical form is whole either way), so the records at
hand answer it.
Measured: m1-nrtu1 / -nrtu2 (tree-QX104M = the map's x104 + cfbe636 + this) against k4ms, the only cases whose output
holds a P160 writer ask (both NR-T userName): the copy's line now says the 3913 run's mark holds the row's value (one
line each, 01:14:06 and 04:32:13); asks 1 -> 0 each (the 20-minute ask gone); no END or STOP line moves.
*Changed (P160 (t), 2026-11-30, the investigator's walk-w45 3, NR-T userName 2, delegated design):* P160 said a run
"holds <v> for JediTaskSpec.userName in its mark", a tie the map makes from the mark's hole (compact_dn) to the
column.  The value the row holds may come another way: insertTaskParamsPanda's 3583 keeps the params' own userName
under a production role, and which arm ran is not printed.  The investigator: say the hole, and that the way is not
read; and never read "the mark holds another value" as "this run is not the writer".  Now the hole is named by its
expression, the tie said as the map's ("in its mark's compact_dn, which the map ties to JediTaskSpec.userName"); the
same value is "the same string -- how the writer came to the value it wrote is not read"; another is "the run may
still have written the row, a value other than compact_dn; what it wrote is not read".  Where compact_dn is made
(3570, from the DN the API hands in) the map does not give for a mark's hole; not said.
Measured: o1-nrtu1 / -nrtu2 (tree-QX104O = the map's x104 + 49939e3 + this) against m1-nrtu1 / -nrtu2, the only
cases whose output holds a P160 run line: one line each; no END or STOP line moves; no asks before or after.
*Changed (P160 (u), 2026-12-01, the investigator's walk-w46 2, NR-T userName 2, the map's RunKey.sources, delegated
design):* P160 (t) named the mark's hole by its expression only; the stage asks where that value comes from (the
submitter's DN shortened, or a name a production role handed in).  The map reads a run key's hole as it reads a
guard's name (`RunKey.sources`, already in x104).  Now P160 says the hole's ways -- through a call, grouped by it and
named by the reach graph's callee (CoreUtils.clean_user_id at 3570: None at 84, the values it makes at 113 / 114, or
dn handed back at 119), or bound in the function (dn at 3572) -- and, for a way ending at the function's parameter,
the ways that parameter comes in by (`sources.param_ways`: through TaskBuffer.py:1624, by get_dn at task_api.py:1531
or 87; '' at common.py:148, or a call's value at CoreUtils.py:126, not read on) (`hole_ways_said`).  What 113 / 114
are made of the map does not record; not said.
Measured: x5n (tree-QX105E = the map's x105 + 29f68de + P186 + P166 (c) + this) against x5m, 69 runs: the NR-T
userName pair's P160 run line (one each) says the hole's ways and how dn comes in; no other line moves by it, no END
or STOP line moves, no asks before or after.
*Changed (P159 (c) with RKU, 2026-11-30, the investigator's u44 Q4, MT-ready-stuck 4 / NT-ready-stuck 7, delegated
design):* P159 (c) asked a span by the caller's mark holes tied to the selection's keys, every hole held to the
row's value: "( id=7 ) label=... resource_type=MCORE".  The records show the global-share arm ran, where 264's queue
hole prints the share's name with '_' and its id hole the share's id: the asked text matched no line.  The map's RKU
(u44 ask 3) gives each hole's uses -- the read site and the name the value is held by there -- and a transformed
hole's transformed_from / through; the read site's added_under keys entry gives the arm the term is added under.
Now a hole restricts the row only where its term's arm holds on the run's printed values (:class:`Kind`): its
uses' held names bound to the printed values (read back into values: "None" is None; a held split by line,
"name@600", is not bound), the map's evaluator reading the tests.  Names no hole holds (target_tasks,
work_queue.is_global_share) are read both ways; an assignment of them that makes every term's arm false (target_tasks:
the call names its rows, P159's naming calls) is left out.  A line counts where under some kept assignment every
restricting hole printed the row's value (through its transform): cloud=None restricts nothing.  The span is asked
by one text per kept assignment: consecutive holes whose arms hold without the line's values, one naming an atom the
assignments set both ways preferred ("queue=MC_Derivations ( id=", "( id=7 ) label="); where only holes turning on
their own values are left, their candidates (the row's value, and the tests' constants on which the arm is false),
at most 16.  A first cut took each hole's arm as an alternative path and asked "vo=atlas cloud="; another read the
mover's own runs too (for P159 (d)), which asked getTasksToBeProcessed_JEDI's loose "vo=atlas queue=": both left.
P159 (d) (NT-scouted-late 3) is not reached here: its stay (64 s) is no span this reading takes.
Measured: qd3-mrs (pin d) / qd3-nrs (tree-QX101D3 = the map's x101 + this) against qx101d / qx101q (x101 +
3ea19c8), the only cases whose output holds a P159 (c) line: no out.txt line moves; their span asks keep their logs
and windows, the strings "( id=7 ) label=... resource_type=MCORE" becoming "( id=7 ) label=" and
"queue=MC_Derivations ( id=" (1 ask in MT-ready-stuck, 2 in NT-ready-stuck).  What the lines show waits for a round.
*Changed (P159 (e), 2026-11-30, the investigator's walk-w40 / walk-w43, MT-ready-stuck 4 / NT-ready-stuck 7, delegated
design):* P159 (c) said the caller's lines in a span with no call naming the row, but not what those calls could
select.  Now (`Rerun._cycles_could_not_return`) each cycle there that called the mover -- a print after the call line
following one before it, on one machine under one mark -- binds the names the mover's selection adds terms under
(`added_under` places' tests), read by the map's ways in through the caller's call (`sources.param_ways`, restricted to
the caller's own def): target_tasks ends at JediTaskBuffer's None (257, 268) on every way, so it is falsy in every
cycle; merge_un_throttled ends at JobGenerator.start's 306 (None) or 324 (an expression), and a cycle's print fixes it
where the map's GuardFrom says its test reads only those bindings -- 325 `not mergeUnThrottled` holds 324's value, and
339 ('only merge is unthrottled') sits in its orelse: truthy; declared `bool | None`: True (`_name_truth`,
`_place_holds`; the link is the binding place, not the name's spelling).  The entries whose places hold so, and the
site's own conditions, are read (`_tree_value`, SQL's NULL failing every comparison) on the row and on each row the
rows file links to it: of the row, the asked column and the columns the selection keys on (P159 (c)'s premise:
useJumbo, NULL) -- never a lock or a time; of a linked row, a column every writer of which is a birth
(JediDatasetSpec.type).  Where each linked row has an entry false, the call could not select the row.  The words go
on P159 (c)'s span part ("N cycle(s) called it at 379; their calls handed merge_un_throttled True xN ... could not
select the row: of the 4 row(s) it joins, each has a term false -- ..."); no STOP or END moves by it.  Measured (x104):
single runs on tree-QX104I (the map's x104 + 7d4cf7b + this) against g5m.  MT-ready-stuck's span (10-29 08:25:49 ..
12:31:07): 1173 calling cycles, each bound merge_un_throttled True by 339, none able to select the row (its input row
by the merge entry -- useJumbo NULL, type not MERGE -- its output and log rows by type).  NT-ready-stuck's two spans:
747 of 747, and 407 of 408 (one cycle binds nothing, said).  Only these two cases' outputs hold P159 (c)'s span lines.
*Changed (P159 (f), 2026-11-30, the investigator's walk-w44 2c, delegated design):* P159 (e) named, for the ready
pair's output and log rows, the term '(tabT.jediTaskID IN (:jediTaskID__in@1855) AND type IN (...': the head of
1871's own condition, which the map writes as the OR of every build's where-clause, the target_tasks build first.  The
cycles have target_tasks False, so that build's terms are not in the statement they ran.  The OR is weaker than the
built statement, so the reading's "could not select" held (the built terms are false too: the merge term, 1810-1821,
on every row), but the term named was not the statement's.  Now the terms added under places that hold are read
first, the site's own conditions last.  And NT's "407 of 408": the one cycle left began before the span (276 at
08:21:39), its call naming the row (the loop cut's 64th, 08:21:45,989), and only its 'got' (399) fell in the span.
Now a cycle is the span's where a line before its call and one after it are in the span.
Measured: n1-mrs / n1-nrs (tree-QX104N = the map's x104 + cfbe636 + P160 (s) + this) against l1-mrs / l1-nrs, the
only cases whose output holds P159 (e)'s reading: the term named is the merge term for all 4 rows (was the target_tasks
term for 3); NT's second span 407 of 407 cycles; two lines each (the reading, and branch 1's END holding it); no END or
STOP line moves.

*Changed (P159 (d), 2026-12-01, the investigator's u44 Q8 walk, NT-scouted-late 3, delegated design):* P8's END
(the mover took the row in the step after another's, in one pass of its caller) read only the moving machine's pass:
PostProcessor.start on one machine, its prepareTasksToBeFinished_JEDI step holding the 64 s.  Whether the caller's
cycles on the other machines selected in the stay, and why they did not take the row (getTasksToBeFinished_JEDI's
`rownum<nTasks` with no order; `jediTaskID>=tabA.min_jediTaskID`, another table's), was not read.  Now, where the
mover is the selection its caller's loop calls (start's 80, between 'preparing tasks ... label=' and 'got {n}
tasks'), the caller's cycles on every machine from the stay's start (less the slack) to the move are read as (C)
reads an agent's (`Rerun._cycles_passed_beside`: agents.cycle_rows on that call, selections, batch_of for the take,
passed_over), and the cycles for the row's label that selected before the take are said in the END with their
counts and why -- P5's refusal, else part 2's reading, else "not read".  Beside the END, never its stop:
`Rerun._read_beside` keeps a reading's asks as context and turns a stop inside it into the reading's end alone (its
asks kept as context).  P188 (a)'s turns are read through it too.
*Changed (P131, 2026-11-25, the investigator's u32 NJ-defined-late 10, delegated design):* P14's producer reading went
on to the producer row's longest stay over the question's span even where the producer held the value it had at the
move since before the row was made: NJ-defined-late's build job finished four days before the job, and the next asked
why it "held finished" from the job's stay's start -- an empty question, with a rows ask (u32 Q3).  Now a producer
whose stay at the move began before the row was made (its creation, `_made_at`, to the second) is said "since before
the row was made (...): not what the row waited on (P131)", with no next and no ask; one whose stay began in the
second the row was made, or later, is read as before (MJ-defined-stuck's build job, activated 08:37:23.328).  What
the row did wait on there (its own lib.tgz input row's status as the job was made) is not read.  Measured (x65,
tree-QP131 against a1296df's runs on the three cases with a producer line, q131-*): NJ-defined-late's line says so and
loses its rows ask; MJ-defined-stuck and NJ-defined-stuck do not move.
*Changed (P79's fourth step, 2026-11-22, the investigator's u3 MT-finishing-late 5):* S3 stopped on "the same guards
against the arms in every pass" where one pass of many showed no way: runImpl's pass 82 printed 'start for finish'
and 'executing finish' at one millisecond and nothing more of the key's, while the other 91 left by 218 (soft finish,
pandaIDs not empty).  Its loop's except past the turn (349) prints with no key, so a raise there leaves no row of the
key; that is not read here.  Where the passes whose way is shown (`Blocked.took`) agree on the guards, those that show
none are set aside, said, and carried (`Blocked.aside`, then `Input`, `Rows`) to the END after, which says them; S4
and S5 read the others.  Where no pass's way is shown, or the shown ones disagree, S3 stops as before.  Premise: a pass
set aside did not move the value (the statuslog shows no move at its time), so what kept it off is the only thing not
read; asking the handler's print in its second on its machine would read it, and is not built.
*Changed (E2, 2026-11-30, the 12 STOPs with every hand stage ok, MT-scouting-stuck 4, delegated design):* stuck, rows
not moved on at the window's end stopped the branch (K77), even where the next question -- the open row's stay -- was
read on to an END (MT-scouting-stuck: the scout job's running kept by the pilot's reports, P104).  A wait on another
object is a hop, and that hop ended: the stuck stay is explained to that end.  Now such a branch ends on it, the
hop's END in its line.  One read on to a stop, or not read on, stops as before.  The late side is unchanged (its wait
ended, an END with the next question, read on or not).
Measured: qe-mss (tree-QX101E) against qq1-umssuck, the one case whose output holds a K77 stuck stop:
MT-scouting-stuck's branch 4 -> END (its hop's END: updateJobStatus kept the value by the pilot's requests, P104);
STOP 4 of 8 branches -> 3 of 8 (JobGenerator, getTasksToBeProcessed_JEDI, doPreProRefine); asks the same (7).

## Row values at a step's time (`held.py`)

### K49. A guard over a column the rows file holds is read in it, by the map's ways and the direction of their changes

Where H3 reads an attribute arm's guards and the run's values decide one not, it is read in the rows file's decoded
column where its name's ways end there (`heldcol`; the analyzer handover's out/tpm/q0/q0-step0.md; tmaeno: "D1",
2026-11-02 23:1x): `task_params`, `jedi_taskparams.taskparams` as fieldtest 5b6d2e9 fetches it.  The map gives the ways
(GuardFrom and ParameterFrom), the changes of the object on each before the read (HeldChange) and after it, before a
write gives the column back (`HeldSource.after`).  A key's presence (`'K' in m`) is read by the direction of each
change: a store, an inner change or a `*` store adds a key or needs it there; a delete, a method, an escape or a call
not read may remove one.  The rows hold K: it was there at the read on a way, unless something may add K after the
read or remove it before; the rows lack K: it was absent, unless something may add K before or remove it after.
Whether the pass wrote the column back is not read: either way these hold.  A key's value (`m['K']`, a literal) is read
as the rows hold it where nothing changes K before or after.  A change counts unless a test on its way reads false: the
tests deciding each call of its `via` and its `at`, early returns included, each read by the map's GuardFrom of that
test the same way, two deep -- TaskRefinerBase 915's `*` store runs only past doPreProRefine 927's
`"preproSpec" not in taskParamMap: return`, and no task case's rows hold preproSpec.  Each way is a route; one the run
shows by a line only its own functions print (the functions holding the calls not every route goes through) is read
alone, else every route is read and a key is decided where they agree.  Every answer rests on the column being read
as the pass left it: no later write of it is read (a later refine's write-back, updateTaskParams_JEDI 1749).  Before
(querier-q), H3 stopped at these guards with "a method the guard reads through (its conditions: ... not read)": 10 of
m-cut2's 13 attribute stops there were extractCommon's guards over the task's parameters.

Not read:
- a test of another form, a part of the value (a way with *steps*), a way ending elsewhere, or whose changes after the
  read were not read (an after-stop other than `no_meeting`): not read on that route;
- a change after the read is counted on every route, whichever route its *via* goes through (more counted, never
  fewer);
- the route by the run's "refining with <class>" (TaskRefiner 282), which every m-cut2 task case prints: it needs the
  map's record of JEDI's factory dispatch (its JD); until then a route is shown in 1 of the 10 (AtlasAnal's "tweaked
  architecture"), and coreCount 53345980 stays read on one route only.

*Shows:* in H3, "'<guard>' read in the rows file's task_params as fetched at <as_of>: True | False | UNKNOWN[, on
<route>, the route its run shows] (KNOWN_ISSUES.md K49)" and each key's reading per route ("'K' in m True on <routes>
(held as fetched[; <change> did not run: <test> at <line> read <value>])", "... not read on <routes> (may be changed
by <changes>)"); the END "its guards hold: '<guard>' read in the rows file's task_params as fetched at <as_of>...: the
column as the pass left it, no later write of it read"; a stop's condition "'<guard>' not read (<each key per route>)".
*Revisit:* when the map records JEDI's factory dispatch (JD); when another column is fetched decoded into the rows file
(`HELD`).

### K22. A row value read at another time than the step's run is not read

The rows file holds the row as it was read (`as_of`, days after the case), and a step reads the row as it was
when its run read it (`held.at_run`, through `Rerun.base_env` with the run's start).  A value the builder read
is taken for the run only where it is the row's key (`--key`); every other one, and every column of the rows
file's `after`, is left unread and says why: when it was read and how many statuslog rows lie between, a count of
rows and not of writes, since a write that moves no status leaves none (bamboo-68, 2026-10-18).  Which
writes between can change a column -- the run each statuslog row was written by, the writes that leave no row,
and the attributes and SET columns each run can change on the object -- is the map's to say
(rows-at-time-design.md §4).  Two readings stay as before: the hand's values (no `as_of`) are read whatever the
time, and so are a job's file rows (`files`), though the builder read them at `as_of` too: their writes are the
job's runs, and they wait for the same facts (tmaeno, 2026-10-18).  The row's creation time is read from `after`
whatever the time, as set once when the row is made (`Rerun._created`, H2's bounds): a premise the map does not
state yet.

Before such a stop, F1 (`Rerun.rows_between`) reads the first of the three: for each statuslog row between the
run's start and `as_of`, the run that wrote it, asked and judged as H2 asks and judges its own row -- the map's
writers of the row's status, their logs at the row's time on the row's host, by the key, every row's asks before
one stop (tmaeno, 2026-10-23, so that the logs of A's rows are recorded before they expire).  A run that prints
the key in none of its records is not found there.  On dc440d8 no writer is such: of the 120 arms with a same or
can pair at level 0 (`JobSpec.jobStatus` 53, `JediTaskSpec.status` 67), the writer's run carries the key in its
mark, or the function spells it in a print, for all but 7, and each of the 7, read in the code, is found by the
key: Watcher.run's mark is filled by `str(pandaID)`; the post-processors' run is their caller's,
PostProcessorThread.post_process_tasks, marked `<jediTaskID={}>`; Setupper.update_jobs prints counts only, in
Setupper.run's run marked by a time stamp, and the rows its arms lead to are written in activateJob's run, marked
`PandaID={}` (2026-10-24, analyzer-handover/out/lim-count.txt).  Asking the row's second instead would not be
enough: it returns every record of that second, and with no key in them the records do not tell which run wrote
the row -- that needs a run matched to the row by another column its mark holds (getJobs' `siteName` against the
row's `computingSite`).

*Shows:* a stop where a step needs such a value (on the record door, H7's implicit else at 785 for A and N, R5's
`job.jobMetrics` for K), saying when the value was read, after F1's section; silent for the file rows and the
creation time.
*Revisit:* with the map's facts: the attributes a run can set on an object and the columns a SET fills with
another value than the one at hand; the writes that leave no row, with the select and the caller each is reached
from, which can set a writer aside with no log asked (updateJobMetrics_JEDI takes only jobs a select found
finished); for F1, a writer whose runs print no key (count again when the pin moves), with its run matched to
the row by another column of the mark.

*Changed (I-4, bundle J, 2026-11-18; the map's KMA, codemap-xliii e554d3e):* a column late's rows-file `after` holds
is read over the window where every arm writing it takes the row by a key from selections that return no row of the
object at the window's start nor at any statuslog row after it up to the reading (`Rerun._written_only_before`, through
`_selection_false`, which follows the writer's parameter up its ways, `sources.Way.site`, where it has no rows
source).  The reading is a try: it asks no log, reads no timeline, and leaves no line or ask behind.  extractCommon's
jediTaskID comes in through the tuple getTasksToRefine_JEDI puts at 1340, `(jediTaskID, None, 'registered',
parent_tid)`; since K-0 (bundle K) a read's constant index after an element step keeps only the parts the map places
there (`KeySource.paths`, `sources._placed`), and a literal None with a step left gives no way (`_none_stepped`), so the
key comes in from getTasksToRefine_JEDI's two selections alone.  It still does not read NR-T-53646395-assessmentTime's
goal: the DEFT selection @1147 has no condition the map reads (another schema's table), so it is not shown to return no
row of the task.

*Changed (K-4b, bundle K, 2026-11-18; the map's (A)(B)(C), codemap-xliii 637d38f, x13zo):* where the selections are
not read at a moment, the writes persisting the arm's object are (`Rerun._persisted_false`): the object goal's arms set
is kept in the refiner (KEY_KEPT), and the map's `kept_hops` name every caller's write persisting it --
`TaskRefiner.runImpl`'s registerTaskInOneShot_JEDI at 602 (`status=:preStatus`, read in the method it reaches,
`flushed_in`) and seven updateTask_JEDI flushes (`status IN (:old___in)`, each element) -- whose status value on every
way the call hands is the literal 'registered' (getTasksToRefine_JEDI's 1340) or the rows of @1369 (registered,
rerefine, staged).  At a moment the task holds none of those, no write lands.  NR-T-53646395-assessmentTime's
getAchievedTasks_JEDI:3283 is put out (`goal IS NOT NULL`, P39).  Not read: an open hop, a persisting write with no
status term, a way of the call ending elsewhere than a literal or a selection whose selects the map gives.  A function
the object is handed to (`handed_to`) is taken as not persisting it, as the map's records say.

*Changed (P18's querier part, 2026-11-22; the investigator's u21, NT-throttled-late 3):* I-4 read no arm that writes
the column as the row is made, so a column a birth and a refiner write was never read over the window.
JediTaskSpec.prodSourceLabel is written by getTasksToRefine_JEDI 1206 (the INSERT making the task) and
extractCommon 130 (put out by K-4b), and vo likewise by 1203 and 128.  L2 said both "not compared" at
releaseThrottledTasks_JEDI@3028, whose route through AtlasProdWatchDog restricts them to managed|test and atlas.  A birth
arm (`birth_arm`, P43's one rule) now counts as having written by the window's start: the row is there as the window
begins, so it was made before (`BIRTH_BEFORE`).  The other arms must still be out at every moment.  When every arm is a
birth, `_born_only` says so first, as before.  Not read: a row deleted and made again under the same key.
On the 46 cases (x18t), five statements go from not settled to refused.  NT-throttled-late: @3028.  NT-running-late:
getTasksWithCriteria_JEDI@2540, throttleTasks_JEDI@2891 and prepareTasksToBeFinished_JEDI@3741.  NT-scouting-late:
@3741.  Each is refused because every route of its calls restricts the label to values the user task does not hold.
The mover releaseThrottledTasks_JEDI still read "by key" (K15): its arm 3022 writes the tasks 3028 picks, but
`_own_select_refuses` read only the select's own condition trees.  It now also takes a select L2 read `refused` (the
statement kinds `missed` keeps), with the words "L2 reads it refused for the row all the window".  A select L2 read
only refused on a call is not taken, and the stuck side (S1, no L2 kinds) is as before.

*Changed (K-1, bundle K, 2026-11-18):* A-4 (`Rerun._row_value_write`) read the row's value of a time column as its last
write only where every arm writes the clock with one offset.  Where the arms write other values too (JobSpec.endTime:
the clock, the pilot's `param['endTime']`, copies of modificationTime, None), the value is matched to the last write the
records show by an arm writing the clock whose clock then is the value, to its second (the records' host clock and the
database's taken as within `CLOCKS_APART`, a second), with no write the records show as run after it; the arms writing
another value are named as having not written the same value again (`timeline-row-value-matched`).  NJ-holding-late's
endTime 15:35:35 was written by updateJobStatus:233 at 15:35:35.751 as the job went holding, so copyArchive main@381 and
@405 (`modificationTime<now-3h OR (endTime IS NOT NULL AND endTime<now-3h)`) read as refusing the row all the stay.  A
value no write in the window matches stays open (NJ-starting-late's columns over a 24 h stay).

*Changed (K-1b, bundle L, 2026-11-18; the map's (E), codemap-xliii c34d245, x13zq):* a passthrough arm copying an
attribute the same function's assignments put on the object in its pass, every way to the copy passing one of them
(`Branch.copied_from`, `copied_open` empty), writes what they write: the clock with their one offset where every one
of them does (`rerun._copied_offset`).  updateJob's 509 `job.stateChangeTime = job.modificationTime` follows 506's
`naive_utcnow()`, so NJ-starting-late's open stateChangeTime arms all write the clock.  A copy on some ways only
(`before`), of another object's field, or of a row's column in SQL (`SET a=b`) stays a value not read.

*Changed (P10, the investigator's u9/u10, 2026-11-18; the map's 3d30ddc, `KeptHop.way` returned / handed):* late's
`after` is read as held all the stay where every arm writing the column is a birth (`_born_only`), now also one that
sets it on an object its function returns or hands on whose kept hops persist it by a statement the map marks as making
a new row (`made_then_born`): JobGenerator's doGenerate:1227 / doGenerateBuild:1983 / doGeneratePrePro:2165 set a job's
prodSourceLabel before TaskBuffer.storeJobs hands it to insertNewJob's INSERT at 3200, so NJ-merging-late's
copyArchive main@170 (`prodSourceLabel='managed'`) compares the row's value.  One way of the object to a birth is
enough (doGenerate also hands the job to helpers at 1277, which persist nothing).  A way persisting it by a write of a
row of the class that is no birth may write a row that existed (the map's caution): it counts only where it leaves the
birth's way, in the function both pass, at a later call line (`_after_on_its_way`: setupper's activateJobs, keepJobs,
updateJobs and archiveJob from storeJobs' 540, after its INSERT at 455/510) -- read by the lines' order, a premise.
Those later writes persist the value the row was born with, no other arm writing the column; hops the map leaves open
(too deep) are not read.

*Changed (the map's P57R (A), x19d, 2026-11-22):* the map ends a kept hop at a call that persists the handed object, a
flush (`KeyFrom.flushed_in`, `flushed_lines`): the job's way through storeJobs' 455 ends there, not at insertNewJob's
INSERT at 3200.  A flush is a birth where every statement it flushes the object into is (`flushed_births`, the INSERT's
`new_row`; `is_birth` reads both), and its births are those statements.  The ways are compared with the persisting
write's own line appended (a flush's is its call), so a write in the function the birth's way passes is read by its
line against the birth's: storeJobs' 455 before setupper's ways from 540.  Without it x19d lost the reading in 8 cases
(NJ-defined-late's main@749 not settled, its branch 3 a STOP).  A flush names only the callee's writes of the handed
object's row (the map, 2026-11-22): updateJobs' 663 into archiveJob names 1697, not archiveJob's hand-ons at 1547 and
1634, whose ppEventServiceJob 5327 and makeFakeCoJumbo 4610 INSERT copies with a sequence's PandaID -- new rows, not the
job's.  x19c's hops listed them as the job's writers, and as births of JobGenerator's arms; both were wrong.

*Changed (P24, 2026-11-19, the investigator's u11 MJ-assigned-late 4, delegated design):* M3(a)-1 leaves a writer of
the time column out where its statement takes the rows of a selection restricting another column of the row to values
the row did not hold all the stay (`stay_value._other_off`, by `held`): getCoJumboJobsToBeFinished's 1489 writes
prodDBUpdateTime by the PandaIDs its 1455 selects at eventService 5, and MJ-assigned-late's job held NULL, so the
row's prodDBUpdateTime 13:20:49 was lockJobsForActivator:941's.  The value all the stay is what `_held` knows, else
`_held_since_birth`: a column `after` holds that no arm but a birth can write (every other arm writes a literal of
another value: eventService's 6, 2 and 4) held that value from the birth.  An arm writing a value at run time, or the
row's own, leaves it not known.  A column read on the way to another's reading is not known (`_held_off`), so no
reading waits on itself.

*Changed (P1's first part, 2026-11-23, walks w17 / w19, the investigator's u4 NT-exhausted-late 5):* M3(a)-1 took
every arm writing the stay's value as one that may have begun it, and P3 named those no print showed then as having
not begun it, a premise.  An arm whose row precondition asks the status in values without the one the row's history
holds just before the stay's row (`Rerun._prior_status`) could not have moved that row in: left out
(`stay_value.before`'s *prior*, `Before.off_prior`), said "not begun by ..., whose row preconditions take another
status than scouting, the row's before the stay (P1)" -- reactivatePendingTasks_JEDI's 4715 (pending) and
kickExhaustedTasks_JEDI's 1980 (exhausted).  Not yet read (the map's BJ-7 / BJ-8): setScoutJobData_JEDI's 1426 sets the
status on the object, which prepareTasksToBeFinished_JEDI's 4075 persists with 3839's clock (so the stay's start value
is 3839's either way), and doPreCheck's 294 runs only on rows getTasksToBeFinished_JEDI's select takes, never a
scouting one.  Its first measure showed `stay_value.asked_values` reading a term against a bind as that value
(throttleTask_JEDI's 2969 `status=:currentStatus` as ":currentStatus"); a bind term now says no values -- the arm is
neither left out here nor put out by stay_value's "its row precondition asks ...".  Where a route is known the map's
`row_precondition_binds` gives the bind's value (S3 reads it so); reading it here is not done.  Measured:
(x44, tree-QP81 vs a05047c's runs) the stay-begun lists lose finalizePendingJobs:4490 (failed) in
NJ-holding-late, restartTasksForContentsUpdate_JEDI 1917 / 1864 in NT-defined-late, setCloudToTasks_JEDI:4275 in
NT-ready-late and getTasksToBeFinished_JEDI:1673 in NT-running-late, each said "not begun by ... (P1)"; the bind fix
lets getTasksToExecCommand_JEDI 4483 (4479 on pin d) and release_task_on_hold 3075 (3069) into the timelines, read or
named as open (NT-tobroken-late's END premise gains 4483; MT-aborting-late asks 4479's print once more); no END's
reading moves.

*Changed (P1's rest, 2026-11-25, walk w19's gaps 1 and 3; the map's BJ-7 and BJ-8):* (1) an arm writing the value on
an object whose every history pair is in another function and lands its value in the row at statements of it
writing the status (the map's `HistoryPair.lands`) is no write of its own (`stay_value._landed_elsewhere`,
`Before.landed`): setScoutJobData_JEDI's six 'exhausted' arms, landed by prepareTasksToBeFinished_JEDI's 4075 and
setScoutJobDataToTasks_JEDI's 3607, said once as "not begun by ... on their own".  (2) An arm writing the status of an
object its function is handed, whose every way up the map's records -- callers' parameters, a `self` field's binding
in `__init__` (FieldFrom), a ListWithLock's elements (a list made empty, appended objects packed from a select's rows,
`heldfrom.held_elements`) -- ends at objects packed from rows a select picks (`Rerun._object_rows`), where each select
restricts the status, itself or one hop up the KeyFrom its key comes by (`_status_picks`: @1699 by @1644's
jediTaskIDs), to values the row's history before the stay never holds (P93's `_status_history`), did not begin it:
doPreCheck's 294, said with the map's stops on the way (the message processor's call not placed) as premises.  The
history check is P93's, with one rule more for whether it is whole: a first row at the row's creation (its creation
column, within SLACK) is the birth's even where other arms write its value (NT-exhausted-late's task: 'registered' at
its creationDate's second).  The stay is then begun by prepareTasksToBeFinished_JEDI:3964 with 3839 alone.
Measured (x65, tree-QX65U against 918d485's runs, 68 runs): NT-exhausted-late alone moves.  Its stay is begun by
prepareTasksToBeFinished_JEDI:3964 with 3839 alone, setScoutJobData_JEDI's six arms said not to on their own and
doPreCheck's 294 not to by @1644's rows.  The begin's clock now known, kickExhaustedTasks_JEDI's time term reads false
all the window, and it is refused (P18) where it was not settled.  No END or ask moves; P93's cases do not move under
the creation rule.
*Changed (P121, 2026-11-25, the investigator's u29):* an arm (2) puts out was still among those P3 names as not shown
either way and printing nothing ("which may have begun the stay, print nothing naming the row as it began"):
NT-exhausted-late's doPreCheck:294, said both ways in one line.  P3's absent and unread arms now leave out those (2)
put out.  Measured (the same runs): NT-exhausted-late alone moves, by that clause alone.

*Changed (P21, 2026-11-22, the investigator's u2 NT-pending-late 3; the map's `message_edges`):* a column of the
question's row that the records show written in the stay is said with its writing passes' sender where a message's
receiver reaches the writers (`Rerun._message_pushes`).  A pass is one machine's writes, each within a minute of the
one before.  The receiver reaches a writer within six calls (`map_reach.reached`).  Said: the receiver, the message
type, where it is sent, and the key as the receiver reads it (`received_as`).  Also the key's pushes in the records:
each sender's call at its line reaches a function that marks its runs by the key (`key_marks`:
BaseModule.push_task_trigger_message, "msg_type={} jediTaskID={}").  That function's records of the key are read
from 90 minutes before the stay to the last pass, each record in that window, since one mark's run on one machine may
span days.  NT-pending-late: the message-driven JobGenerator's passes at 06:07:06 on aipanda085 and at 06:26:44 and
06:46:43 on aipanda082.  The key's pushes are at 04:29:06, 05:06:29, 05:26:35 and 05:47:14, none in the stay; the
last is on aipanda088, 23 s before the stay began.  Which push started which pass, if any, and when the receiver took
it are not read: the receiver's own runs are not asked, and the records do not pair them (the hand saw each pass about
60 minutes after a push, as an observation).  Only pushes of a type the edges send count: the type is in the push's
mark.  The pushes are read from the records alone, and nothing is asked.  The mark cut to the key's hole ("jediTaskID=N
>") would take every marked line of the key over hours.  The mark's other hole holds the type, which the map ties to no
sent value, so a narrower string cannot be made.  A window the records do not hold says nothing.  The reach is matched
by function name, so a name shared with another file's function counts.  It is also matched on any column the
statement compares, so the line appears beside writes no message drove: MT-scouting-late's hourly lockedTime writes by
getTaskWithID_JEDI are an example.  It says reach and pushes, not that a message drove the writes.

*Changed (Q2, 2026-11-23, the investigator's walk w18 on u25a NJ-defined-stuck 7):* a route of calls was read refusing
the row only by its own record (its pairs, restricts and condition trees).  lockJobsForReassign@847 adds
`prodSourceLabel IN (:label__in)` only under 818's `labels != []` (the map's `added_under`), and the route records carry
the labels each copyArchive call hands only elided (`[...]`), so the term was in no route's record: "2 of 4 route(s)
refuse it", by status alone.  A term a statement adds under a test of its own parameters now refuses the row on each
route whose constants pass that test (`Rerun._added_on_route`), the term's values gathered over every build -- the row's
label is in none of them, so in no call's list.  A test is read only where every name it reads is a parameter the route
hands a constant (an elided list `[...]` is a list with elements); a select's pairs only where every place adding them
decides them.  Measured (qx105s vs m44s, the 57's s runs on x44s): lockJobsForReassign@847 goes from refused on a call
(2 or 3 of 4 routes) to refused, every call refusing it, in NJ-defined-late (and its r run), NJ-defined-stuck and
NJ-assigned-stuck; no END moves.

*Changed (P81's querier part, 2026-11-24, walk w20 on the investigator's u1 NT-toabort-late 10):* the lockedTime
timeline read lockTask_JEDI:2755's write at 00:36:12.670 (ran, aipanda087) and no later write, but did not say why the
pass that wrote it left it: JobGeneratorThread.runImpl, which calls lockTask_JEDI at 920 (and 763 / 794 / 824 / 862),
writes lockedTime again at 942 (None, the last input) / 947 (now), which updateTask_JEDI persists at 949 under `status
IN (pending, preprocessing, ready, running, scouting, topreprocess)`, and the row was toabort: 0 rows.  A write the
records show ran in the stay now says it stood as far as its callers go (`Rerun._stood_by_callers`, `Timeline.stood`) where every
place its junction's `called_from` names first lies in a function whose own arms of the column all ask the stay's
status in values without the stay's value -- none of them lands while the row holds it.  Not said where a call is cut
(`…`), a caller's arm takes the value or asks by a bind, the write was only reached, or it was before the stay
(the row held another value then: NT-scouted-late's lock at 14:30:29.994, the stay from 14:34:02, said so in the first
measure and taken out).  Why that pass made no jobs
(goForward false: the brokerage's gshare throttle, the hand's step 10) is not read: it needs the broker's mark key
(the map) and the passes' records.  Measured: NT-toabort-late's lockedTime line says "the write at 00:36:12.670 by lockTask_JEDI:2755 stood as far as its
callers go: they (JobGenerator.py:763, 794, 824, 862, 920, 1855) write the column again only by runImpl:942,
runImpl:947, whose row preconditions take status in [pending, preprocessing, ready, running, scouting, topreprocess],
not toabort (P81)"; no other run of the 57 and qo1's says it.

*Changed (P81b, 2026-11-25, the same walk; P81's half):* the pass that made such a write is now asked for.  A caller
whose run makes a mark anew each turn of a loop, the mark holding the row's key (the map's `RunStart.per_turn_of` and
the key's `columns`: JobGenerator's runImpl, `<jediTaskID={} datasetID={}>` at 622 for each turn of 613), is asked by
those marks on the write's machine from SLACK before the write to SLACK after (`Rerun._stood_passes`,
`Timeline.stood_pass`).  Unanswered, the asks are kept for a records round and the timeline says so.  Answered, the
caller's last turn begun by the write's moment is the pass, said with what its prints settle of the caller's guard names
(P52's reading, the map's `GuardFrom.at_prints`: goForward, True at 632 and False at seven places), or that they settle
none; no turn begun: said, with whether the window was searched whole.  The pass's env is the row's alone (`base_env`),
not the values its own prints give, so a place whose tests read those values is not shown run.  Measured as P26a:
NT-toabort-late and NT-throttled-late gain one ask each, panda-JobGenerator.log on the write's machine from 10 min
before the write to 10 min after, by runImpl's turn marks (calling at 763, 794, 824, 862 and 920); the records hold no
such log yet.  No other case has a stood write.

### K79. A write a print reached is read as run where the statuslog shows its statement's status, and as none of the row's where its key's selection takes other states

A timeline (Q1) reads a write of a lock or time column as `reached` where a print shows the pass reached it but not its
statement's run: its value then widens the column's bounds.  NT-breaking-late's lockedBy was NULL from
prepareTasksToBeFinished_JEDI's 03:57:57 UPDATE, which getTasksToBeFinished_JEDI's 1644 (`lockedBy IS NULL OR
lockedTime<...`) reads, but both that write and the lock 1690 took at 03:58:05 were reached only.

*Changed (K-2, bundle K, 2026-11-18):* (a) a reached write is read as run where a status arm of its function the map
ties to it (`stay_value.tied`: `same_pass`, or the status statement's one arm of the column, one call running both)
writes the value the statuslog shows within two seconds (`Rerun._statement_ran`): prepareTasksToBeFinished_JEDI's 4075
writes 3971 'tobroken' and lockedBy only by 3839.  A statement writing the column by two arms says nothing of which ran
(updateJobStatus's 241: endTime by 233 or 67).  (b) A reached write whose key comes only from selections' rows, each
selecting other states than the statuslog holds then, is none of the row's (`_selection_takes_other_states`): the 1690
lock takes 1644's rows (prepared, scouted, breaking, toabort, passed) while the task was tobroken.  Only the history
subject's state is read at that moment, not the selections' other terms (K17).  NT-breaking-late's END now says the
lock term was true for the row before the take.
*Not read:* an unlock whose statement writes no status (NT-passed-late's updateDatasetsToFinishTask_JEDI 4352); a
copy of another column not tied to the write it copies (updateJob 509, the map's (E)).

*Changed (K-3, bundle K, 2026-11-18):* a later print of the row's value is a witness of an earlier write.  (b) A must or
count print read as a write shows, in holes the map names columns of the row's class (`SkeletonHole.columns`), the
row's other columns as its pass read them (`_printed_columns`); a time column's printed value, earlier than the print
by more than two seconds, is matched as K-1 matches the row's value to the last write before the print whose clock it
is (`_clock_write`): that write ran, and the column held the value from it to the print, no arm writing it there
(`Timeline.witnessed`, `Rerun._printed_witnesses`).  NT-defined-late: unlockTasks_JEDI's 897 printed lockedTime
14:56:41 on aipanda081 at 15:57:05.666, so getTaskWithID_JEDI's 1818 lock on aipanda082 at 14:56:41.571 ran and
`lockedTime<:lockTimeLimit` held from 15:06:41.  (c) The statement of that write (`KeyFrom.writes`) ran: its write of
another column at that print is read as run (`Timeline.tied`, `_tied_witness`: 1847's lockedBy), and an open arm whose
every statement writes the witnessed column too, by NULL or a clock, did not run while it held -- save near where its
clock could be the value (`Timeline.quiet`, `_tied_quiet`).  (a) A term `IS NULL`/`IS NOT NULL` is said on its column's
states where it surely held and where it surely failed (`_timeline_state_term`), its states' timeline said once where
no other line says the column and it shows a write in the stay or a term on it reads something sure, read from the
records at hand (`_states_at_hand`: such a note asks no log): `tabT.lockedBy IS NULL` at
getDatasetsToFeedContents_JEDI@130 surely false from
14:56:41.571 to 15:57:05.666.  (d) A term comparing a time column with the clock is said where it surely failed too
(`_timeline_failed_spans`, `timeline-term-failed`), and, where nowhere, where it did with the open arms named:
NT-exhausted-late's kickExhaustedTasks_JEDI@1968 `modificationTime<:timeLimit` (240 h, its marks print it) over an
eleven-hour stay.  (e) A write a print reached is read in its pass as the judge reads a run, one candidate on that pass
(`_judged_in_pass`): a must row of the arm missing there (rule 4), it did not write (`timeline-not-run`); a row
printing only on a path through it, it ran, at that row's record -- where its statement picks its row by the key
alone (`_picks_beyond_key`: lockTask_JEDI's and updateDatasetsToFinishTask_JEDI's `lockedBy=:lockedBy` ran without
the run showing they took the row, so their writes stay reached).  NT-running-late: propagateResultToJEDI's 4404
`SET walltimeUnit=NULL` under `if numDone in [5, 100]:` ran only in the 17:20:30 pass, the one printing its 4406
'trigger recalculation', so `walltimeUnit IS NULL` held from 17:20:30.555 to the 17:20:39.615 take.  An arm writing
the clock is never None (`_none_premised`).  The moment the pass read the
value is not in its records: it is said at the print.  *Not read:* a selection's terms as a witness where no print of
the value is (a multi-row select's `lockedBy IS NOT NULL`); a printed value no write the records show matches; an
entry built under a test every route settles (`if not force_read:`), which `_false_between`/`_false_spans` still leave
out (the notes read it).
*Changed (2026-11-22, the P1 walk):* where a term neither surely held nor surely failed at any moment, the line said
"surely held at no moment of the stay", which reads as "false all the stay".  It now says "neither surely held nor
surely failed at any moment of the stay".  Where the value as the stay began is open both ways (the timeline's first
bounds), it also says that this is what is not read.  NT-exhausted-late's kickExhaustedTasks_JEDI@1968 term is such a
case: the term needs modificationTime older than the clock less 240 h, over an eleven-hour stay.  Its seven open arms
all have values the map reads (the clock, an hour or a day before it), so they do not decide it; the value as the stay
began does.  Asking the writers from the stay's start less the width (P1 as first put) would mean ten days of logs.
Narrowing which arm began the stay, and whether it writes the column with the status, is the way left.

*Changed (P1's value-free way, P20's need stage and P90, 2026-11-22, walk w6's W6-b and w7's q4, the investigator's
u25a; the map's AI and AI-2 in x19p and AI-3 in x19r, `HistoryPair.taken` / `taken_if_landed` / `writes_taken` /
`writes_given`):* a mover whose every arm writing the class's history column has a call
after it in its pass that records the history row -- taken on every way from the arm, and writing the row on every
way through it -- left a history row for every pass that wrote.  `Rerun._history_shows_no_write` reads it so: where
the row's history, kept over the whole stay, holds no row strictly between the stay's start and the move, no arm of it
wrote the row in the stay, and judgement 3 says "did not run" without asking its logs, whatever its selection's
terms were.  NT-exhausted-late's kickExhaustedTasks_JEDI (1982 -> record_task_status_change 1989) and
NJ-merging-late's killJob (1031 ... 1075 -> record_job_status_change 1139, one transaction from 898) are the cases.
`recorders(taken=True)` keeps only such pairs: a pair is reachable, not taken, by the map's first reading, and a first
build that took every reachable pair was held back (it ruled out about fifteen movers on NJ-defined-late on pairs
read as reachable only).  AI-3 adds a pair taken where the arm's own statement changed its row
(`taken_if_landed`: kickExhaustedTasks_JEDI's 1989 under `if nRow > 0` after 1983's UPDATE; a pass whose UPDATE
changed no row wrote nothing), said "where its write changed the row", and reads a call's literal arguments and the
callee's defaults into `writes_taken`, the configuration it takes as given named in the line (`writes_given`:
record_job_status_change's `record_statuschange`).  Only a pair whose history row is the arm's own counts (`row`
'same'): a 'can' pair's row is one the pass can write -- on some way, an element among others -- not the one it
wrote, and a first measure on 712d68e that counted them ruled movers out on that alone.  On 712d68e every task-side
pair is 'can' (an SQL arm's key is followed into the call, and 'can' is the most the follow says, kickExhaustedTasks_JEDI's
1982 -> 1989 too, which walk w6 read as one task), so P1 is said on the job side alone (killJob 1139,
killEventServiceConsumers 827, killUnusedEventServiceConsumers 1018, resetJob 371) until the map reads such a pair
'same' where the key is bound alike (its AU; afe669b reads them so).  P90: a stuck stay is read the same way to
as_of.  The history decides only where the logs do not (not asked, no run found, asks unanswered): a mover that ran
in the stay is followed as before, why its passes did not move the value being the answer's, and the history is said
beside it.  Read before the logs, as first built, it said "did not run" of updateTaskStatusByContFeeder_JEDI, whose
run NT-assigning-late's logs hold (q3z on afe669b).  A dump without the fields pairs none, so nothing is said there.  A statuslog row's `time` is to
the second and the stay's ends to the microsecond, so rows are placed by `time_extended`; a row with no
`time_extended` in an end's second is that end's row where it is the only one there.  *Not read yet:* P1's value side
(the walk's (2)): which arm began the stay and each writer's offset as a number (the map's AC, AD).  A write that
leaves no history row (killJob's DELETE meeting no row in a race saves no status either) is no write of the column.
*Changed (2026-11-23):* the line says the history's span the reading checked to cover the stay (`history-kept`: the
rows file's `retained_from` to `as_of`), as judgement 3 says its window.  *Changed (P90 on the map's BA-1 and BI,
470fd8f):* a history call that writes the row only where the value changed (`writes_taken_if_changed`, `writes_taken`
False: updateTask_JEDI's callers, under task_complex_module.py 1515 `if nRows > 0:` / 1569 `if statusUpdated:`;
updateJob's, job_complex_module.py 712 `if status_changed:`) was no recorder.  `recorders(held=<the stay's value>)` now
takes such a pair, where the map reads its row 'same' (BI: the way the arm's object must take to the writer), for an
arm whose outcome is a literal other than the stay's value: every write of it changes the value, so every pass that
wrote left a history row, and the line names the tests ("where the value changed (...)").  An arm writing a value known
at run time (`runtime(...)`, `passthrough(...)`) or the stay's own value is not taken: it can write the held value,
which such a call does not record.  On x32 every such pair was 'can' and the reader took none; BI reads 'same' 53 of
the 59 task-side pairs on s (54 / 60 f, 52 / 58 d).  *Not read:* the 6 left 'can' -- TaskRefiner runImpl 586's
tmpTaskSpec bound otherwise (x3) and doPreProRefine's self.taskSpec held by no parameter (x3).  Measured (ba3 vs t39, x39s / x39d, the 57): 26 runs change (20 on s, 6 on d), no END / STOP line
but NT-throttled-late's by P108's wording; the reader rules movers out by P1 in each -- doPreCheck, doBasicPostProcess,
post_process_tasks, setOnHold, 1 to 4 a run ("not ruled out" 7 -> 5 in NT-assigning-late, 19 -> 15 in
NT-scouting-late) -- and never one writing the stay's own value (setOnHold's 'pending' in NT-pending-stuck).
*Changed (P90 on the map's BL T, the map's 3126627, 2026-11-24; the investigator's u25a NT-exhausted-stuck 5, NJ-defined-stuck 6,
MT-ready-stuck 7):* the writers K19 still kept in those three stuck stays were all arms with no taken recorder: pairs
the map read 'same' and reachable but not taken, because a test in the pass decides whether the history call runs.  The
map's BL reads them: T1, a count test after the arm's own UPDATE, as `taken_if_landed` (setCloudToTasks); T2, the call
made only where the pass's test on the value fetched before the arm says the value changed, as `taken_if_changed` with
its `taken_tests` (getTasksToExecCommand 4434 / 4440 / 4443, updateJobStatus 227 / 240); R3, archiveJob 1383 read
'same' at 1392; T4, setScoutJobData_JEDI's arms recorded by setScoutJobDataToTasks_JEDI's call, `taken_if_landed`.
`recorders` takes a T2 pair as it takes `writes_taken_if_changed` (one rule): for an arm whose outcome is a literal other
than the held value, every pass that wrote changed the value, so it left a history row; the line names the tests.  T1
and T4 come in through `taken_if_landed` as before.  Measured (x48's 68 cases, the rr6 and rr1 cases on their rows): no line moves, on
x52 (3126627) nor on x65 (10b479f, after BL's R1 and CG).  The reader takes T2's pairs -- NT-exhausted-stuck's
getTasksToExecCommand_JEDI 4434 / 4440 / 4443 -> 4514 (a debug run on x65s) -- but a writer is said not to have run
only where every arm of it has a recorder, and its 4436 and 4446 (no `taken_if_changed`) and 4469
(`passthrough(JediTaskSpec.oldStatus)`, BL's key-column identity, open) have none: the writer stays with K19.
*Revisit:* when BL's T3 and the key-column identity land.

*Changed (W13, the investigator's u10, 2026-11-18):* the IS NULL notes said `lockedBy IS NULL` surely false over
stretches where the records show JobGenerator's unlocks (updateTask_JEDI's printed binds `:lockedBy None`, 'updated 1
rows'; NT-pending-late, NT-scouting-late): E-3 (`stay_value._moves_only`) had put runImpl:941/946 out of the stay, their
statement at 949 "writing the status too".  949 flushes taskSpec's changed fields (the map's `KeyFrom.flushed_in`),
so an unlock pass writes no status.  A flush now puts an arm out that way only where the map ties it to a status arm
(`_writes_status_with`, `stay_value.tied`: doBasicPostProcess's 76 with its 77, flushed together at 116); a SQL
statement as before.

*Changed (P67, the investigator's u10, 2026-11-18):* an arm whose every statement is a flush is read off the flush's
printed binds (`Rerun._flushed_writes`): the WritePrint of the flushed statement (`object_map`) prints the statement
and its bind map in a run of the row's key; a record whose map holds the column's bind with the arm's value (None for
an arm writing None, another for one writing a value) is its write then, `ran`, unless the statement's count print
says no row changed; with the logs searched whole and every log asked, the arm is read whole.  NT-pending-late's
lockedBy is NULL from each JobGenerator pass's unlock (updateTask_JEDI's 1483 at 06:07:06.797, 06:26:45.347,
06:46:49.944) to the next lock; NT-scouting-late's from 17:45:58.478 to 20:03:00.  *Not read:* which caller's pass ran
the flush -- every arm writing that value by a flush of the same statement reads the record.

*Changed (P102, 2026-11-23, the investigator's u26a MT-pending-late, as corrected by p102x):* L4 placed the mover's
turn where every value the column's timeline leaves was surely false: reactivatePendingTasks_JEDI's modificationTime
term to 12:25:29.556, on 12:05:29.556 and on updateTask_JEDI's write at 12:24:16.063, which a print (1483) reached but
none shows ran.  A pass on aipanda084 from 12:25:34.335, after that turn, did not take the row, and L4 stopped: "why it
did not is not read here".  The pass not taking it says the write ran.  Where exactly one write a print reached lies
between the stay's start and the first pass not taking the row, `Rerun._landed_by_a_later_pass` reads the statement's
turn twice: with that write dropped it was not surely false at that pass; with it read as run the turn moves on, every
pass that did not take the row ended before the new turn and the taking pass began after it.  Then the write is read as
run and L4 ends from the new turn, said as read, not shown: no print shows the write ran (the harness on the first
form), and the premises are that no other write of the column lies there -- only writes a print reached are counted,
the open arms named, as L4's END names them, as having not written it -- and that the statement's other terms held at
those passes as at the take (no print or row is read for it).  Otherwise the not-read line says why: two or more such
writes (which ran is not read), or a pass after the new turn that still did not take the row.  Measured:
MT-pending-late (m-Tef6-cut2, x41d) ends: the turn at 12:44:16.063, 141 passes after 12:25:29.556 not taking the
row (the first on aipanda084), and aipanda091's pass from 12:44:22.864 taking it at 12:44:22.933; in the 57 and
qo1's sets it is the one run L4 stops at a pass not taking the row.

## H steps

### K20. H2 asks a value the history's rows hold over a window, on every machine

For a subject the status history's rows hold beside the status (`JobSpec.computingSite`), H2 asks the
logs from the row before the last stretch of rows holding the value (or the row's creation) to the
stretch's first row (`windows.value_held`).  A row holding the value says it was there by then, not
which run wrote it, so no machine is named; the pairs of a writer and the history row its run writes,
which would name the row's time and host, are the map's to say (build2-design.md 7, the second stage).
A value written after the last row has no row to close the window, and a task's creation time is not
checked (`parts.History.created`): both stop.  A subject no history records or holds takes no time from
the status's rows, though its values may be spelled as the status's: until 10-29 H2 took the status's row
holding the value as the subject's time (`JediTaskSpec.superStatus` 'done', three of the harness's cases;
`oldStatus` too).  Its writers' arms are asked instead (K37).

*Shows:* a stop at H2 naming the column, the last row or the creation time; asks of every machine.
*Revisit:* when the map says which history row a writer's run writes.

### K37. An attribute no history records is timed by its writers' arms, and only where every arm says the time

`attr_time` (the harness's ask b, tmaeno: "please do", 10-29): where every arm H1 names writes the time it runs
(`runtime(CURRENT_DATE)`, `runtime(naive_utcnow())`), the value is the write's time and H2 asks the run at it, on
every machine (`windows.value_now`); else each arm is placed on the object's history by the map's HistoryPair (row
same or can), the statuslog rows the placed passes can write are asked in one round (rows holding the statuses the
history call records where they are literals, any row otherwise), and read newest first (K38): the first whose pass a
writer is shown to write in is the write that left the value, the answer (below).  Only the last write is
asked; one of the same value before it is not.  An arm on no row of the object -- its pairs are another object's,
the map does not follow the object to its pass's history call, or it has none -- may have written the value after any
row.  Since 2026-10-31 two such arms are read all the same (tmaeno: "build both", 13:2x).  A birth (`born`, K29: the
INSERT that makes the row) wrote as the row was made: its row is the scan's last, at the row's creation (the map's
`tables[].creation`, the rows file's value), asking nothing, an arm that may have written there and is never the
answer by elimination -- getTasksToRefine_JEDI's INSERT INTO JEDI_Tasks (1209) writes taskName as a uuid4 placeholder
the value then held need not be.  An arm whose function marks its runs by the object's key (`marked_by_key`: a
`function_prints` run whose mark's key holds the class's identity) is asked over the object's life, from the row's
creation to when the value was read, on every machine (F3, `windows.lifetime`), for its mark as its rows' prefix
prints it with the key (`key_marks`: "changeTaskSplitRulePanda < jediTaskID=53351604 >", "; jediTaskID=53351078;
siteID="), not the key alone -- a task's ID is on every line of the calls listing it (getTasksToBeProcessed_JEDI), and
the door would then ask each such mark whole (K13; the harness, 10-31 14:00).  Since 2026-11-15 (tmaeno's OK,
14:44:05), such an arm whose write is the time it runs (`attr_time.NOW`) is asked around the value alone, from the value
less SLACK to the value plus SLACK, for its own marks (`windows.near_value`).  If it wrote the value, it ran then, on
its own clock, which its log's times use too.  The window does not hold the write (`holds_write`): another arm may
have written the value.  The premise is that the run's records span the write's time within SLACK.  killJob writes a
job's endTime this way (pin s 1021, 1024), but the map gives the value as `runtime(currentTime)`: it does not resolve
the local to `naive_utcnow()` (below).  So NR-J-7422160126-endTime is still asked over its 47 h life; the
resolution is asked of the map (11-15).  Each run found there whose mark holds
the key is read as a row is, by its first record's time among the rows (`_runs_as_rows`), asked for the same marks; a
run naming the key in its lines alone is another call's.  A life with no run, its logs shown to
name the key and searched whole, is no pass of those writers, and one not searched whole leaves them open, newer than
any row.  Any other unplaced arm stops H2 at "every writer of <subject> on a history row of the object, a birth or
marking its runs by the object's key ... (k of n not: K37)" before anything is asked: its absence from a log cannot be
shown.  Counted on C4b's map (out/k37c, tools/k37_inserts.py): of the 264 unplaced arms of jobs and tasks, 9 are the
one birth's (getTasksToRefine_JEDI's INSERT), and of the other 255, 133 are in a function marking its runs by the
object's key, 85 by another object's (changeTaskPriorityPanda's <jediTaskID> for a job's currentPriority), 26 have
no run of their own (printing through a caller, K25), 11 a mark with no key (doForPriorityMassage's "label=user").
It also stops where H1 names no writer (a value the pilot reports through updateJob's SET, which the map does not
read).  A name bound to
the time earlier in the pass (`timeNow`, `now_time`) or the time less a span (`CURRENT_DATE-1`) is not read as
the time.  Counted on the harness's 57 (attr-time-shape.md): every arm placed 23, some 13, none 18, no writer 3;
the map not following JobGeneratorThread.doGenerate's jobSpec back to runImpl's storeJobs leaves 12 of the 18
(asked of the map, 10-29).

A row is asked, and read, of the logs of the writers whose passes can write it alone (`attr_time.row_writers`,
`readings_of`; the harness's to-querier-61, step 1, tmaeno: "go with 1", 10-30): before, every row was asked of every
writer's logs, so a writer that can write any row kept every log in every window.  No row is left out by it.  Which
rows a writer's pass can write is still read from the history call's recorded statuses only: a pass that records the
status at run time can write any row, though it moves the object on only from the statuses it picks it up at --
TaskRefiner's pass from registered, rerefine and staged.  Telling those from a writer that takes its row by a key from
outside (updateJobStatus, the pilot's PandaID) needs the key's source of the pass's status write (step 2, not built:
S1's census lists TaskRefiner.runImpl as a writer by key at 31 task values, and updateJobStatus as a kept mover at
activated and waiting, so neither its kept movers nor its writers by key tell them apart).
*Changed (P42, the investigator's u4 B16 stage 2, 2026-11-22):* a history call's recorded statuses are read with its
way past every arm of the status (`HistoryCall.passed`) and its unread values (`hole`): either lets its row record
any status (`attr_time.recorded_values`, `ANY_RECORDED`).  Before, a pair reaching updateTask_JEDI's 1570 (no value
of its own, passed) and killChildTasks_JEDI's 1581 ('aborting') was read as writing 'aborting' rows alone, and
AtlasAnalPostProcessor's lock refresh (updateTaskLock_JEDI 142, its pass writing the 'done' row through
doBasicPostProcess) was asked at none of NR-T-53653480-lockedTime's six rows.  In the dump x18ls, 10 history calls
record values and a passed way, 4 a passed way alone.  NR-T-53639338-modificationTime, which ended on updateTask_JEDI's
1443 at the 15:29:16 row, now stops on two asks there and at 15:02:57 (the shared-mark records of one machine at one
second): prepareTasksToBeFinished_JEDI's 3839 and getTasksToRefine_JEDI's 1200 reach record_task_status_change calls
the map marks passed (4080's and 1337's), so their passes can write those rows too, which they were not asked at.
And a writer whose write is its clock plus a settled offset is read as Q3 reads one on no history row, asking
nothing, where its pass writes a history row too (`_clock_out`, `_no_run_at_hand`): it ran at the value less the
offset if it wrote the value, so it is out where that is outside the object's life, where the selection its key comes
from returns no row of the object then, or where the write persisting it takes the row in other states then
(`_persisted_false`, as the stay-value reader pairs the two; Q3 reads this for an unplaced writer now too); and, its
runs marked by the object's key (`key_marks`), where its logs are in the records over that time, SLACK either way, and
searched whole there, and hold no run of it.  Else it is asked at the rows its pass writes, as before: a row its pass
writes at the value's own time tells its run on one machine, where the window would ask every machine.
NR-T-53653480-lockedTime's updateTaskLock_JEDI is out so: panda-JediDBProxy.log over 00:55:11..01:15:11 on every
machine, asked for getTasksToBeFinished_JEDI's 1628, holds no run of it.  (Asking every such writer over the window
instead, not at its rows, was measured: NR-T-53639338-modificationTime stopped on two new asks and
NR-T-53655760-modificationTime's END lost the 'done' row its pass wrote, updateTask_JEDI's 1443 writing the clock in
the pass that writes the row; and runImpl 947's lock, `taskSpec.lockedTime = naive_utcnow()`, asked JobGenerator.log
over 00:55:11..01:15:11, which no record holds.)
*Revisit:* the hand's reason for the lock refresh is its guard -- `naive_utcnow() - lock_update_time >
timedelta(minutes=5)` after `lock_update_time = naive_utcnow()` (AtlasAnalPostProcessor 79, 177), so it writes only
in a post-process lasting five minutes, and this one lasted five seconds.  Reading it needs the test read as "five
minutes after the stamp" (the map's GuardFrom names the stamp, naive_utcnow at 79 and 178, but not the comparison)
and the time the pass took the key: its way stops at the objects getTasksToBeFinished_JEDI builds (`object`) and at
the message processor's call (`missed`, PostProcessor.py 132), so `_selection_false` reads no selection.  The hand
puts JobGenerator out by its selection's statuses; runImpl 947's write is persisted by updateTask_JEDI with
`oldStatus=JediTaskSpec.statusForJobGenerator() + ["pending"]`, which `_persisted_false` does not read (no kept hop
for 947).  A writer its key does not mark is still asked at the rows its pass writes.

The pass H2 answers with is when the attribute took the value (attr-time-shape.md 6, P5; tmaeno: "OK", 10-30 15:03):
result.json's `wrote` names the arm, whether its run shows the line ran (`shown`; else H2 left it by elimination: the
one writer of a value that is its time), the call it is read at for a writer that prints nothing (K25), the statuslog
row whose pass wrote it (none for a value held or a value that is its time), the window asked and the run, and H3 ends
there (END) where the arm has no guard or every guard holds in the run's values -- or, for an arm its run shows ran,
where none is read false (K54).  A condition read false, or not read for an arm no run shows ran, is named in H3's
stop; a guard read through a call is read as any other (K74).
Before, an attribute went on as a status does and stopped at H3 "a method the guard reads through" for an arm with no
guard: 12 of the 14 attribute cases H2 answered on the harness's round-2 snapshot.

An arm left by elimination names no run (`wrote.run` null), and its guards are read in the rows' values alone, its
H3 stopping at "a run that shows <arm> ran" where they do not all hold: no run shows it, and the run the judge read it
on is any of the key's at the window, on any machine -- a server's panda-DBProxy.log run (insertTaskParamsPanda, a
day long, the key on one line) for rescueUnLockedTasksWithPicked_JEDI and get_tasks_for_periodic_action, JEDI's
(the harness on xii's T, 10-30 20:2x; tmaeno: "fix it in xii").  Its END names the writer's logs not searched at the
window instead.

*Shows:* "-- row n of m" in H2 and its judgement per row, "<writer>:<line>: n row(s)" for each of several writers;
"END <subject>=<value> written last by <arm>[, called at <call>] (shown in its run; it has no guard | its guards hold
in the run's values | its guards hold as its run shows it ran ('<condition>', ...)[; the others in the run's values]),
in the pass of the statuslog row <status> at <time>: <run>", or "(by elimination: no run shows
the line ran; it has no guard | its guards hold in the rows' values), at <time>[; not searched there: <log> on
<machines>]"; "<arm> ...; a birth: it wrote as the row was made" or "; its runs are marked by the object's key",
"F3: <arms> asked over the object's life, from the row's creation at <t> to when the value was read at <t>",
"-- row n of m: a run of <key> at <first>..<last> (F3)", a possibility "may have at the row's making <t>" or "at the
object's life <t>" (result.json's possibility rows carry `f3`: made, run, span or open); a stop "every writer of
<subject> on a history row of the object, a birth or marking its runs by the object's key ... (k of n not: K37)",
"the object's life, to ask <arms> over: <why>", "when the row was made, for the birth <arm> ...", "a writer of
<subject> in the map", or at H3 "the values its guard reads at its run (its conditions: '<condition>' read false |
not read)" (one over a column the rows file holds is read there, K49) or "a run that shows <arm> ran, to read its
guards in (by elimination; its conditions: ...)".  A status's arm its run shows ran stops at "where the values
its guards held on come from, its run showing it ran (...)" (K54; "the values its guard reads at its run" for one no
run of its own shows), and with no guard at "<arm> has no guard of its own to read: what made it run is its callers'"
(both "a method the guard reads through" before querier-q; the analyzer handover's todo, 2026-11-02 22:47:54).
P43 (the investigator's u10; 2026-11-18): the map now follows the object (codemap-xliv's ``KeptHop.way`` returned and
handed), and an arm that sets the value on an object a birth then persists is a birth too (``rerun.birth_arm``: born,
or P10's made then born) -- JobGenerator's doGenerate:1248/1250 (cloud), 1301 (gshare) on the job insertNewJob's
INSERT at 3200 makes.  On a subject no history records as its own, such arms on no history row leave the statuslog
row's try for a birth's try at the row's making (``_births_apart``): the row shows the value, not their write.  A
birth's try now asks the run that made the row: the logs of the INSERTs' functions (``birth_statements``), for the key,
over the making less and plus EDGE, on every machine, whole; a run there is said ("the run that made it: ...") and
which arm wrote is still not read; an ask no record answers is kept, with no stop.  *Premise:* the making's time is the
row's creation column, and the INSERT's function prints the key in its run (insertNewJob's ``inserted <PandaID>``).
*Revisit:* when F3 is to read a writer marking its runs by another object's key (the job's jediTaskID, which its row
holds; the birth's run's mark holds it too); when a writer only reads the row into its spec (getTasksToRefine_JEDI and
the like) is told apart.

*Changed (P41, 2026-11-19, the investigator's u4 NR-T-53653646-userName and NR-T-53655760-userName, delegated design):*
a writer whose change the map says is taken back (`Branch.taken_back`, read by `which_ran.taken_back`) is dropped
before the arms are placed, with a word.  Either every way from it takes the change back (`resetChangedAttr`) before
its object is written or handed on, or every way that keeps the change prints a line (`open_prints`) under a guard
false with the arm's target holding the value, no other binding of the target reaching that print.
`_check_task_with_unprocessed_inputs` sets `original_task_spec.userName` to the user's DN at 2272 and takes it back at
2286; it keeps it only where `original_task_spec.userName in ["", None]`, printing "has an empty DN" at 2277 first.
A value that is not empty did not go to the row by 2272.  *Premise, said:* a later write of the object takes its changed
attributes only (a reset changes what is written as changed; a write of the whole row would take the value).
*Revisit:* when the map says whether the object's later writes are changed-only.

*Changed (P40 (b), 2026-11-25, the investigator's u4 NR-J-gshare 1; walk w18 Part 2 (A); the map's BJ-6 and MI):* a
writer on no history row whose runs no mark of the object's key names may still print, on every way to its write, a
list whose elements fill the `IN` list its statement keys the row by: reassignShare's 441 `Start reassigning
{jedi_task_ids} ...` before the jobs UPDATE at 524 `WHERE jeditaskid IN (...)` (the map's `Branch.must_names`, part
`element`, JobSpec.jediTaskID).  `Rerun._element_listed` asks its logs over the object's life (F3's window) by the
literal text before the list and reads the runs whose print there lists the row's value of that column as a whole
number.  None in the life, the logs searched whole: put out (it did not write the row then).  Some: said with their
times, and it stays unplaced -- a run listing the task need not write the job (a locked task skipped at 488, a share
not a leaf at 446 / 448, a job's status outside the statement's), and which did is not read.  Not searched whole, or
unanswered: it stays unplaced, said so.  Measured on x65 (the map's 10b479f; 40 s cases, 17 d cases and the side
sets): NR-J-7424203630-gshare alone moves -- reassignShare's line and two asks (panda-DBProxy.log and
panda-JediDBProxy.log over the job's life by the text before the list), its stop the same until they are answered; no
case reaches the map's other element names (getCommands, ackCommands).

### K38. H2's scan of the rows names the arms that wrote last or may have, and each walks on where none is the one

Over the statuslog rows a writer's pass can write (K37), newest first, each row's pass is read three ways
(`Rerun._scan`, `_row_at`, attr-time-shape.md 5; tmaeno: "a Fork over the possibilities, I'd say", 10-29): an arm shown to
write ends the scan; a row whose logs, searched whole, hold no run of the key, or whose arms are excluded, has no
write and goes; an arm the run does not show ran (kept), whose own condition is not read (K25's stand-ins), or whose
logs were not searched whole may have written and stays, with what is open named.  Before (querier-at), a row where
the judge chose no writer was passed over as "no writer ran" -- for a judgement that could not decide too -- and an
older row's write was taken as the last.  Where one arm is shown to write and nothing newer may have, H2 goes on
from it; else it stops naming each arm left with its rows, code `one-of`, and result.json's
`possibilities` lists them (arm, rows, premises).  Arms, not rows, are the possibilities: the steps after H2 explain
an arm, and an arm's passes differ only in the run read.  An arm whose passes are all older than the newest shown
write is not among them.  None read on any row: "a pass that wrote ... (none shows a writer's pass)".  A single
window (a status's row, a value held, a value that is its time) is judged as before where the judge chooses a writer,
and a stand-in chosen there is read the same way.  A stand-in's arm shown to write goes on as an arm that prints does (attr-time-shape.md 6,
P2; tmaeno: "the order does not matter much, so let's keep clearing the second stage", 10-30 14:47): H3 reads its
own guards, on the caller's run, whose passes and record after the call stand for it (`Wrote.via`).  One writer
that prints nothing can be called twice in one pass, once shown and once not (setSuperStatus_JEDI from
updateTask_JEDI and from getTasksToBeFinished_JEDI): the arm and the row are one, so the answer stands and the
other calls are said; which of them was last is not read.

Where H2 decides nothing, each arm left walks on from H3 (`Rerun.arms_left`, the second stage's first half): at the
newest row it may have written at, and where an attribute's guard reads false there, at its next; with none left it is
excluded.  A branch ends (END), stops (open), or is excluded.  What is open in it has kinds, given where it is found,
not read off its text (`Premise`): not in the data (its run, in logs searched whole, does not show the line ran), not
read (its runs not shown to name the key, a condition, the functions between a call and the arm, a birth's run, and a
stop's own, unless coded asks or rows), not recorded (logs not searched whole, a stop on asks or rows).  The arms not
excluded are the answer: one that ended is the END, with what it rests on and the older rows it may have written at
instead; else END "written last by one of the N arm(s) left, which the data does not decide", result.json's
`outcome.code` `one-of` and each arm in `branches` (its row, premises, kind, kinds, text, and what it put in
result.json, such as H3's `wrote`).  None left: a stop, no arm could have.  An arm stopped on asks or rows stops the
run on them once every arm is walked, so that one round records them.  L1 (`--late`) goes on with the one arm left as
what moved the value on (`Rerun._the_arm_left`; analyzer handover qk-design.md (M), M1), on the run H2 read it on, and
every END after rests on it (`Rerun.rests`), code `one-of`; with more than one left it does not walk them, and its
stop names them as before.

H2's single window at a status's row, where the judge chooses no writer, is read as one row of the scan (H2-1, the
analyzer handover's qk-design.md, 2026-11-14; tmaeno: "OK"): it stopped at "which candidate ran", where the scan
reads the same verdicts and forks -- two rules for one question.  Its unexamined arms (no pass of the key at the
window, K47) go where their logs were searched whole and shown to name runs by the key, and stay as may have where a
log is not (`_unshown`): the scan's premise, a log's.  It is weaker than the one this paragraph asked for before, an
arm's (every way that takes the row prints the key, the map's K19).  MF-7396944927's 'failed' at 14:46:00, which
stopped with process_job_report:416 and 441 and archiveJob:1813 each of which may have written it last in the adder's
pass, ends one of 16 arms: those three, and 13 whose logs (setupper's, datasetManager's, Watcher's) hold no line of
the job in the records, asked at the row's second alone -- not read.  On the live sets (the analyzer handover's
o2p) 7 cases end so, all one-of, and five late questions stop at L1's arms instead.  A window with no row (a value
held, a time) has none to read so and stops as before, and so does one whose time is handed.  Where the judge
chooses a positive writer over kept ones at the same window, the single window still picks it, which the scan would
not: 4 definite ENDs rest on that pick (MJ-running-late's 'holding': updateJobStatus:242 shown, process_job_report:416
kept on an adder run of the same second).

No run of the key at a row is no write only for a writer whose log some row's records show naming the key -- a run of
it there, on any machine (`Rerun._named`).  JobGenerator's pass marks its lines `<jediTaskID=... datasetID=...>` and
prints no PandaID, so its log holds no run of a job it made: the 12 job attributes it writes were read as no writer's
pass at every row (the harness's to-querier-62; tmaeno: "please do (b)", 10-30 13:0x).  A writer not shown so
may have written at each row with no run (`_unshown`), its premise "no line of <log> in the records holds <key>".
Asking its log by the key its mark holds (the job's jediTaskID, which rows.json has) needs the map to say what fills a
print's prefix; asked of the map 10-30.  Which of a pass's arms wrote last where several did is not read either: the
order of their points in the caller (TaskRefiner.runImpl calls extractCommon at 211 and doRefine at 284, in its
loop over tasks) says it only where no loop inside the pass holds both, so it waits for the run's records to say it.

*Shows:* "-- row n of m", "wrote: <arm>" / "may have written: <arm> (<premises>)" per row, "no run of <key> at
<time>: no writer's pass of a log that names it" where a writer's log is not shown naming it; "<arm> wrote, read at
<call>; in the same pass also <calls>, the same arm: which call was last is not read"; a stop "one arm that
wrote <subject>=<value> last, of k left: <arm> (wrote at 'status' time | may have at ...); ... (KNOWN_ISSUES.md K38)"
(L1's, more than one left); "the one arm H2 left moved it on, <arm> (<premises>; KNOWN_ISSUES.md K38): the late question
goes on with it", and each END after it "...; it rests on: the one arm H2 left moved it on, ..."; "k arm(s) left: each
walks on from H3", "==== n of k: <arm> (<rows>)" and "==== n: reached the end | STOP ... |
excluded ..." per arm, "<arm>'s guard <g> read false in the rows' values at <row>: it did not write there; its next
row, <row>"; an END "written last by one of the k arm(s) left, which the data does not decide: 1 <arm>: ended; 2 <arm>:
open (<kinds>); ... (KNOWN_ISSUES.md K38)", or the one arm's END "...; it rests on: <premises>; or at an older row it may
have written at: <rows>"; a stop "an arm that could have written ...: each of the k left is excluded"; at a single
window, "the judge chose no writer at the row: it is read as one row of the scan, each arm that wrote or may have
walking on (KNOWN_ISSUES.md K38)", then the row as the scan reads it.
*Revisit:* with L1's arms where more than one is left; a single window's positive pick over kept arms (to be read as
the scan reads it, one-of: tmaeno's OK 2026-11-14, a step after H2-1, measured first); a log no record shows naming the
key, asked over the object's life (H2-1's arms not read); when the map says what fills a print's prefix (then ask a
writer's log by its mark's key).

*Changed (P66, 2026-11-18; the investigator's u9 W12):* a write statement's printed bind map (P35, `printed_write_arms`)
compared a printed time with the row's value as text, so a time printed to the microsecond never was the row's DATE
value: NR-T-53655760-modificationTime's 'done' pass printed `':modificationTime': datetime.datetime(2026, 11, 15, 4, 37,
31, 304478)` at updateTask_JEDI's 1483, its 1443 stayed kept, and the scan went on to the 'prepared' row, whose branch
END said 3839 "written last" though updateTask_JEDI's 'done' write followed.  A printed time is now the row's value at
the precision the row holds it (`which_ran._value_match`): a fraction below half a second is the row's second whether
the column cuts or rounds it; from half a second on either second may be it, so it is neither the same (no positive)
nor another (no arm excluded by it).  The END is 1443's, in the 'done' pass.

*Changed (P38b, 2026-11-25, H2-2's Q2 and walk 3, delegated design):* P35 read a write statement's printed bind map only
off a record one print of its function read alone (`printed_binds`), and the timeline's `_printed_write` took none
another print read as well.  setScoutJobData_JEDI prints its scout write and its merge write in one form (1191 and
1221), the two binding `:walltime` to walltime and to mergeWalltime, so Q2's 15:27:31 run of NR-T-53639338-mergeWalltime
held two records each print read, neither was read, 1217 stayed kept, and H3 ended it "open (not in the data, not read)"
(K38).  A record is now the statement's, though another print reads it as well, where its text names every column the
statement binds (`which_ran.statement_named`; by the attribute, in any case; not an object's `valuesMap`, whose text
holds only the columns changed): the merge write's `SET mergewalltime=:walltime, ...`.  And where the printed bind holds
another value than the row's (`_value_match` False), P35 excludes the statement's kept arms: it wrote that one there
(H2-2's Q2: a printed value not the row's says the writer did not write it).  Measured on x65 (the map's 10b479f) with
rr8's and rr9's records, 68 runs: NR-T-53639338-mergeWalltime's END is now "written last by setScoutJobData_JEDI:1217",
P35's, in the 15:27:31 run; NT-pending-stuck's updateTask_JEDI 1443 is excluded (its 1484 statement printed
`:modificationTime` 09:32:31.279; the row holds 09:32:39), and its condition's writer is lockTask_JEDI:2755 alone, where
two arms were left (K38); MT-scouting-late's, NT-running-late's and NT-scouting-late's timelines read
setScoutJobData_JEDI's 1187 off its 1191 print, not 1148's, and a walltimeUnit hold ends at that write; no other line
moves.

*Changed (P126, 2026-11-25, the investigator's u30 W24, HT-scouting-late 2, delegated design):* a hole the map's capture
puts in one group with its neighbour -- no literal between them, `trace.line_capture` -- gave the group's text as its
own value (`which_ran.hole_values`).  prepareTasksToBeFinished_JEDI's 4076 prints `for jediTaskID={jediTaskID}{(f' since
{errorDialog}' if errorDialog else '')}`, so the key's record read as `<key> since #ATM #KV action=set_exhausted ...`,
"another than the key's", and P36 (`after_key_others`) excluded 3964 from H2 though the run held the key's own 4076
record, the statuslog row's second.  Such a hole now gives no value of its own, for every reader of
`which_ran.hole_values`.  P36 still reads another's where the group's text cannot hold the key at the hole
(`hole_holds_none_of`): the group's first hole holds the text's start, so a text not starting with the key is another's
-- MT-scouting-late's 4074 record with an empty errorDialog, its text another task's ID alone, still excludes 3966 and
3969 there; the last hole holds its end, a middle one a part.  Measured on x65 (the map's 10b479f) with rr8's to rr10's
records: no line of the 68 runs moves against P124; a first version that read no shared hole at all lost P36's
exclusions in MT-scouting-late's and NT-running-late's runs (another task's ID alone), which this keeps.
HT-scouting-late-53640847 (P116's hop case): H2 now takes 3964 by P1 (4076 printed newTaskStatus in the key's turn),
setScoutJobData_JEDI:1426 kept, and the late question goes on from @3696's take at 23:14:21.652 to a stop at U2, leaving
27 L2 log asks.

*Changed (W10, 2026-11-18; the investigator's u8/u9):* an arm H2 left among others whose run no record shows ran and
which has no guard of its own ended its branch as "written last ... (no run shows the line ran; it has no guard)" with
nothing read for it: NR-J-7423807701-cloud's doGeneratePrePro:2174, for an evgen job.  Such a branch now ends
"written last by ... if it ran (...; it has no guard of its own, and its callers' conditions, which made it run or not,
are not read)": the branch still ends, and one left alone when the others are excluded is still the answer, as the
K38 design reads it; an arm left by elimination or on the only way ends as before.

*Changed (P43's first step, 2026-11-21, the investigator's u10/u11 NR-J cloud, delegated design; the map's SPX,
codemap e704f2d):* a guard H3 leaves unread that calls a method of an object -- `taskSpec.cloud_as_vo()` or its
negation -- at the test of the `if` around the arm, where the map's Runnable asked at that line says the method
runnable, is read by running it (`rundef.run_definition`, `Rerun._guard_by_spec_row`) with the fields it reads from
the row of its class the question's row names by that class's identity (the job's `jediTaskID`, a column set once as
the job is made), as the rows file's `rows_by_key` holds it: false excludes the branch, as a guard read false does.
A guard on the question's own class reads its own row in the rows file, as fetched.  A row the rows file does not
hold is asked (place `row`), the branch stopping as before.  NR-T-53639338-mergeWalltime's `taskSpec.mergeOutput()`
now reads true on the task's own row (other guards still unread); NR-J-7423807701-cloud asks its task's row; with a task row whose splitRule holds no CV (a synthetic check only) doGenerate:1248 is excluded and
1250's `not (taskSpec.cloud_as_vo())` reads true.  Second step (`Rerun._callers_shut`): an arm no run shows ran,
every way into whose function the map names (its EnteredFrom, none open) is a call under a guard read false the same
way, was not reached: its branch is excluded -- doGenerate calls doGenerateBuild at 1169 only under
`taskSpec.useBuild()` and doGeneratePrePro at 1151 only under `taskSpec.usePrePro()`.  With the synthetic task row,
NR-J cloud's four arms leave doGenerate:1250 alone, the hand's WORLD branch, its other guards unread.  Not read: a
method with arguments.  Where the map's rundef is not there (master's map before the train), nothing is read.
The method's Runnables asked in the function's file are read before the statement is walked to the guard's `if`
(`guard_if`): none, and nothing more is read.  Before (6e88bf2), every guard calling a method walked there first; in
querier-x, which has no rundef, the path never ran in its tests, and the map's throwaway merge with the train (11-22)
failed a test whose stand-in pathcond has no `ancestors`.

*Changed (P35 (e), 2026-11-22, the investigator's u4 NR-J prodUserName, delegated design):* an arm left that writes
its column as a copy of another column of the row's own class (the map's `passthrough(<Class>.<attr>)` outcome) did
not write last where the rows file holds the two columns with different values: its branch is excluded
(`Rerun._copies_another_value`).  Checked: every writer of the copied column the map names writes it before the copy
in the same function or as the row is made (insertNewJob's 3079 is prodUserID's one writer); another writer leaves
it not read (the harness's review of 7aed7aa).  Not checked, a premise the exclusion says: the copy is stored as
assigned -- no truncation or conversion between the two columns on the way to the row -- and the rows file's values
are the row's as fetched.
NR-J-7424719827-prodUserName: insertNewJob's 3085 `job.prodUserName = job.prodUserID` is excluded and the answer is
3082's `clean_user_id(job.prodUserID)`, shown in its run, in place of "one of 2 arms left, which the data does not
decide".

### K39. S1 names what a mover's rows wait on only where the map states it, and does not ask whether it ran

A mover's statement can select its rows by another column too, one other functions write: ContentsFeeder's 130
takes a task at defined only while its dataset is toupdate or defined, and restartTasksForContentsUpdate_JEDI's 1844
sets the dataset toupdate for the tasks its 1830 selects at defined.  The map records these on the read site
(`ReadSiteNode.wakers`, ix's 6 b, A only), and `wakers_of` takes, for each statement giving a mover rows, those the
map states (the branch's outcome is the value) and whose write is handed rows selected at the value (`keyed_at`).
S1 says each under its mover where the mover is not dropped, and says a mover it drops as reaching no write that is
one of them as their waker -- restart at task defined and at dataset toupdate, which S1 dropped with nothing more
before.  A waker keyed by a statement whose function moves the subject on from the value itself is said a candidate:
that pass may take the row on before the mover sees it (prepareTasksToBeFinished_JEDI's 4001 / 4006 for JobGenerator's
1871 at task running, keyed by its own 3694; the map's own doubt).  Not said: a write the map does not state (tier
2), one keyed by rows of other values, and what the map does not read -- a command row (getAchievedTasks_JEDI's finish
into PRODSYS_COMM, read by TaskCommando's 4339: the map's B) and a Python test on a row read by key
(AtlasAnalWatchDog's `tmpFileSpec.status == "finished"`: C).  So no waker said is not "nothing wakes it".  S1 does not
ask whether a waker ran for the row, nor read the row's other column against the term.  On pin m (x13ixA1m) the
census has 17 kept movers naming 41 wakers, 13 of them with a candidate, and 4 dropped movers said as wakers, all at
the task's and the dataset's statuses.

*Shows:* "<mover>: its rows wait also on <waker>@<line> writing <subject>=<value>, which <reader> asks ('<term>'),
for rows selected at the value" (" -- a candidate: ..."); "<waker>: not a mover, but it writes ...: its waker";
result.json's mover entries' `wakers`, and a `K39` reason on the dropped one.
*Revisit:* with step 2 -- asking a waker's runs for the row, and the row's other column against the term (on tmaeno's
word); and with the map's B and C (map_todo MV).

### K11. After H4 the next question is always H5, the traceback

*Retired with H4 (K74):* no step leads to H5 now.

`Rerun.set_by` returned `Raised` only.  A call H4 chose that does not fail by an exception has no other
way on.

*Shows:* a stop at H5 ("a traceback through <function> in the run").
*Revisit:* when a case reaches H4 with a value set without an exception.

### K33. A traceback of another version of the code is placed by its frames' source text, where it is unique

A run's traceback prints the lines of the code it ran, and the pin is the code the case is read against: since the
pin moved to panda-server 32907fe6 (tag 1.1.0 and #841, 2026-10-29), the replay cases' logs (written by 1.0.x on
09-28 .. 10-14) are read against other code, and a log of 1.1.0 itself is too: #841 moves lines in 8 files
(`adder_gen.py`, `job_complex_module.py`, `base_module.py`, ...).  `records._place` reads a frame whose line holds
other text at the one line of its function -- every def of its name in the file -- holding the source the traceback
printed, keeps the traceback's line (`Frame.moved_from`), and H5 says it ("frame <file>:<the traceback's line>
<function> is line <n> of the pin by its source text").  `rows.raised_in` places such a frame the same way.  A
source line printed twice in the function, or not found there, leaves the frame unplaced, as before -- the version's
own lines are not known -- and H5 says, on the line before its stop ("the frame's source line matches the corpus"),
the lines of the function holding it ("at no line" or "at lines <a>, <b>").  The text matching says the same
statement, not the same code around it: a guard that changed between the versions is read as the pin has it.

No case's frame has moved so far.  K's stop on the new pin is not a moved line: its statement is gone.  8ec5f109
("Fix KeyError in decompose_id_map for alternatively staged-out outputs", 2026-09-30) is K's own failure fixed, and
pin m's `decompose_id_map` holds the printed `sub_to_dataset_map[tmp_dataset]` at no line.  So K and K-rec, the only
cases that reach R1-R5, stop at H5 on the pin.  The other position the cases are keyed by is a rows file's answer
to L3 ("getJobs@<line> ..."): `data/D-rows.build.py` (the analyzer handover's, not this repo's) writes D's answers
under the statement's line on both pins.

*Shows:* H5's line for each frame placed so; H5's "holds the printed source at no line" before a stop where the run's
statement is not the pin's.
*Revisit:* when a case's logs come from a version whose function no longer holds the printed line, or holds it twice
(a pin of the case's own version); when another step keys a reading by a line of the code; when a current case
reaches R1-R5.

### K34. An exception relayed from another process is read as raised inside the corpus

`pandajedi/jedicore/Interaction.py`'s `__call__` hands a method call to a child process over a pipe and raises the
class the child returned with the child's string (`raise retException(strException)`, line 272 on pin m).  The
traceback the parent prints ends at that line, in the corpus, while the exception came from what the child called:
in an example of 10-29, `AtlasTaskSetupper.doSetup`'s `registerNewDataset` failed by Rucio's ORA-20101.  H5 takes an
innermost frame in the corpus as the line that raised and goes on to R1-R5, which would read the relay's `raise` as
panda's own failure; the boundary is the pipe, as WrappedCursor -> oracledb is one H5 sees.  No case has reached it,
and that example likely would not (not run): doSetup's except returns a code and sets no status, so H5 would find
no traceback through the function H4 chose.  A traceback raised by panda's own line comes from a bug and is rare
(tmaeno, 10-29); R1-R5's cases are K and K-rec, read on the pin of their version (8e24aa1a-f2), since K's bug is
fixed on the current pin (K33).

*Shows:* R1 reading `Interaction.py`'s `raise retException(strException)` as what raised.
*Revisit:* when a case's traceback ends in a relay of another process's exception.

### K35. A binding in a loop over rows the investigation does not have is unknown

`false_guard.Walk.elements` gives the rows a loop around a step ran for, from the rows file's collections.
A collection the file does not have (None) is kept apart from one of no rows (`[]`): a binding of a name
in a loop over the first is an origin of unknown value and reach, so the name's other bindings are not
taken as all it held (`Walk._choose` takes none of them alone); a keyed write there leaves the key set
opaque and the container not rebuilt, as before.  A loop over no rows ran no write: the container gains
nothing from it, and its key set can be whole.  The file's rows are taken as the run's, as for any
collection.  Until 10-29 `origins` left such a binding out and a loop over no rows read as one over rows
not had.  `G.part` still matches the printed key by value, and a binding of unknown value beside it does not
make the match two.  H7's implicit else read without the job's file row says the row is missing before its
stop.

*Shows:* "@<line> runs in a loop over rows this investigation does not have" among a name's origins in R2.
*Revisit:* when the harness's fetch answers the walk's ask for the collection (K36, stage 2).

### K54. An arm its run shows ran ran under its guards; a status's says the values they held on, where its run printed them

H2's positive (a row printed only on a path through the site, P's proof, or P read with the other verdicts) says the
site ran in the pass, so its path condition held there.  H3 takes that for a guard the run's values leave unread
(`Rerun.wrote_by`, design D1's G, out/after-q/d1s-design.md; tmaeno: "C2", 11-03 17:30).  It is not taken:
- for a stand-in (K25), whose run is its caller's and shows the caller's call, not the arm;
- where a guard reads false: the value decides, as before (K37: an older row, or excluded).
A guard read through a call is read as any other (K74; before, it went on to H4).

An attribute then ends at H3 (K37): "its guards hold as its run shows it ran (...)".  A status does not: what it asks
is why the arm ran, and that is where the values its guards held on came from.  H3 stops on it, each guard with the values its run printed (V, `Rerun._held_on`, `changed.printed_at`):
- a hole of the term, or `str()` of it, at a row before the guard's `if` or after it, nothing between able to change
  it (`changed.holds`, R's rule (ii));
- or a hole of a chain one assignment after the `if` binds to the term, the term holding up to it and the chain from
  it to the row (setupper 1107 `job.ddmErrorDiag = disp_error[disp]`, printed at 1108);
- read as the map's evaluator reads a printed value (`put_printed`).  Text is not ordered: a guard that orders a value
  read as text is not read (a printed time, with or without microseconds).  A guard the values read false is a stop
  of its own: the run says it held, so the reading or the positive is wrong.
- In a loop that holds the site, only the records the key is on are read, and only where each of the loop's rows
  printed once among them: that is the key's one pass, and the loop is read as gone round once (`flow`'s *once*).
  datasetManager's FinisherThr runs over its jobs, setupper over its jobs.

Measured as u1 against train xx's T (xxT, 11-03 18:51; out/d1/u1-predictions.txt, every prediction held), it moves
5 walks in 9 cases and nothing else:
- hs06sec and queuedTime in m-cut, m-cut2 and attr go from STOP H3 to END H3 (6 cases);
- the 3 m-failed statuses stop at H3 with their values:
  - datasetManager run:735: nTokens 1, nOkTokens 0, endTime 2026-10-31 12:45:38, timeOut 2026-10-31 13:40:26.260951;
  - Watcher run:117: modificationTime 2026-11-02 11:59:24, endTime NULL;
  - setupper subscribe_dispatch_data_block:1105: disp_error[disp] "... could not register subscription", through
    1107.

*Shows:* "END ... (shown in its run; its guards hold as its run shows it ran ('<condition>', ...)[; the others in the
run's values])"; "STOP H3: where the values its guards held on come from, its run showing it ran ('<condition>' held
on <term> = '<value>' (row <fn>:<line> at <span>[, as <chain> bound at <file>:<line>]), ...; ...)"; "STOP H3: its run's
printed values read '<condition>' false on ..., though its run shows it ran".
*Revisit:* when S, the values' sources by the map's trace (d1s-design.md, tmaeno "C2"), is built: a status ends there.

## `which_ran`

### K53. A print that begins with a hole is read on the line its logger wrote

A logger with no mark of its own writes a message whose first word is the print's first hole: datasetManager's
FinisherThr.run prints `f"{job.PandaID} Finisher : Kill"`.  The log's parser (`records.PREFIX`) takes any first
word for the instance token, so the record is token "7392812614" and message "Finisher : Kill".  The map's pattern
begins at the space after the hole (`\ Finisher\ :\ Kill`), so it never found the message, and no run of the writer
was readable.  `Row.texts` reads a print that begins with a hole on the message and, failing that, on token + " " +
message, the line as written; `matches` and `capture` take both, and the hole's value is read there.

- *Only a print that begins with a hole.*  On the line, a pattern can also find a mark's own words.  For example
  `tmpLog.debug("update")` in updateDatasetLocality_JEDI found "update" in its never-closed mark's name
  `updateDatasetLocality_JEDI < taskID=...`.  For a print beginning with a hole, the token is that hole's value.
- *Measured by the records* (out/tk/tk_probe.py, every answer of records, records-cut, records-cut2 and
  records-snap, the rotated files' included).  Of the map's 235 statements whose print begins with a hole, 8 rows in
  52 records are misread, all datasetManager's: FinisherThr.run 696, 707, 709, 727, 730 and 753, ActivatorThr.run
  863, and ActivatorWithRuleThr.run 963.  22 rows are read on the message, since their loggers have a mark.
- *Measured by the walks* (tk1 against ck1).  Only MJ-transferring-stuck's text moves, in m-cut and m-cut2: its
  datasetManager pass now reads its printed values, and run:735 is excluded with [730] not in the run, in place of
  all four of its must rows.

- *The writers' table reads it the same way* (I-5, 2026-11-17).  `rows._found`, which `line_writers` and
  `whole_writers` read every function of the dump by, searched the message alone, so a record of such a print had
  no writer at all.  `which_ran._rows_shown` counted that as the function's own, but I-5 found no other function
  reading ActivatorWithRuleThr's 963 records whole and kept ActivatorThr's 863 hits on them (measure bJ4m).  A row
  whose print begins with a hole (`records.LEADING_HOLE` on the map row's text; 52 rows with no prefix in x13zgd) is
  now searched on the line as written too.
- *Not read: a print whose text begins with blanks* (17 rows with no prefix in x13zgd, e.g. `f' killing {...}'`,
  `'    -> skip ...'`, `f' >>> action=...'`).  The parser takes the blanks with the level, and the map's pattern
  begins with them, so neither `Row.texts` nor the table finds such a message.  Revisit by reading a pattern's
  leading blanks as optional (the map's pattern or the querier's reading of it).

*Shows:* nothing of its own; the rows of such a print are found and captured.
*Revisit:* when the map's pattern for a markless logger's print says where the message begins (the token split
off), or the parser knows which loggers have a mark.

### K21. Runs of the key in several logs are one run only where one ran inside a call the other made

H2 reads a run of another log as a part of the question's run (`which_ran.inside_call`) where both name the same
machine, the map's reach goes from a function printed in the outer run into the inner run's candidate through a
call c of that function, and the inner run's records fall between the outer run's last record before c and its
first after (c's `must_rows`): DBProxy's archiveJob inside the adder's updateJobs (A, K on the record door).  Every
such c is tried, at each of its lines (`ReachCall.lines`), each asked of the map's reach on its own (`rerun._called_at`):
the adder's process_job_report reaches archiveJob from 400 and 471.  A log line names no process, so this is
inferred: another process on that machine calling the same function for the same key while the call was open would
be joined too.  Calls between the same two prints (the two arms of an `if`) cannot be told apart by the records, so
each whose pass holds the inner run is named.  A call with no print every path runs before it, or none after it
before the next statement that can leave the block (`must_rows` stops there: the next statement calls too, or the
prints after it are in arms), is placed by the run instead (`which_ran._between_records`): the outer function's two
records in a row around the inner run, none of its rows read between them, and c on a path from the one's print to
the other's that prints nothing else (the map's `flow.runs_between`: one flow, whose ways include a statement raising
to its handlers).  Other calls can run between the two records, as between c and its print before
already; only those the map's reach takes to the inner's function are named, so the join rests on the reach for the
rest.  On x13vi1k such calls are half of what the join tries between two logs of a status's writers, and 9 of
JediTaskSpec.status's 33 values had no other; a path holds 129 of the 132 lines with no print after, 1 of the 21 with
none before (out/h2b/h2b-predictions.txt, h2b2 and hb1, 2026-10-29).  A call no such path holds, or a function that
prints nothing, leaves the runs apart: the adder's 400 (the prints above it each return, so only 471 places
archiveJob).  So does the file door, whose files name no machine.  Apart, no run is the question's, as before (Fr1,
2026-10-14).  The line before still says each candidate is judged on its own run.

*Shows:* "one run: <log> <first>..<last> ran inside the call at <file:line>[ or <file:line> ...] of the run in <log>
(between <record> and <record>), on <machine>", and rule 3 "runs inside the call at ..." for its candidates.
*Revisit:* when a log line names its process or thread; when the map says which prints precede a statement.

### K23. A function whose rows land in several files is read in one run of one of them

A candidate is judged on one run, of one log.  A row the map places only in other files than that run's is neither
shown nor missing there (`Row.lands_in`, `rows.absence_trusted`): its lines are not read, so it neither excludes the
candidate nor proves it.  The runs of the other files are not joined to the candidate's, as K21 joins runs only
inside a call.  On ced60ed, 2 of the 1093 functions with prints have rows in different files (`rows.split_files`):
pilot_api's `acquire_jobs` and `update_job`, in panda-PilotRequests.log and panda-api_pilot.log.  Neither writes: on
dc440d8 the map's reach gives them no assignment and no write, so neither is a candidate of H1, H2, F1 or S1, and no
step meets the limit today (2026-10-24).

*Shows:* said: "<function>'s rows land in different files [...]: a row is read only in a run of a file it lands in (KNOWN_ISSUES.md K23)".
*Revisit:* when a writer's rows land in several files (compare `rows.split_files` with the writers when the pin
moves); when one pass's runs in several files can be joined by the key, the time and the machine.

### K24. S3 names no guard that no test above the arm says, and reads no callee's test nor a later write's

S3 (`Rerun.blocked`) names the guard the passes made false against the nearest arm, then goes on from the `if` that
tests it (`guard_if`): one above the arm whose test is the guard, or for `not (t)` one testing t with the arm in its
`else`.  A branch's path condition also holds guards no test above the arm says.  A local's branch carries the
bind's guards beside the assignment's, its line the assignment.  A later write that replaces the value adds the
negation of its test (`pathcond.literal_values`; the map's PC adds more for fields, setter calls and map keys).  Named,
such a guard stops S3 at "the if whose test is ...", so S3 withholds, never answers wrong.  The dump holds each entry
as text only, and one function can hold several `if`s of the same text (`storeJobs`' `match is not None` at 267, 288
and 305), so the querier cannot place them itself.  A guard the map marks `  [in f()]` (`alias._produced`) is tested
in a method the function calls, in that method's names.  One the map's PC marks `  [at N]` is a later write's test
reading a name given a new value after the branch's write (the write's own place among them), its names as they
are when line N's test runs; a pass holds one value per name for the whole pass (`stable_holes`), which may have
been printed before the write, and read so the entry could be false where the later write never ran.  S3 counts
either neither false nor true (`E.read_elsewhere`), as any guard the passes leave unknown: on an `[at N]` entry S3
is as it was before PC, and can name a guard whose flip alone would not move the value.  On 5e84330's dump
(`tools/s3_guards.py`, 1,202 branches, 2,803 entries) 80 entries of about 31 branches have no test above the arm,
207 of 43 branches are marked `[in f()]` and none `[at N]` (PC not built); S3 meets `[in f()]` guards on
JediTaskSpec.status at registered, rerefine and staged (TaskRefiner.runImpl), none of them in a case of mine
(2026-10-25).

An arm's guards are `pathcond.path_condition`'s, the tests of the `if`s enclosing it, and since 2026-10-31 each early
exit's above it that `pathcond.enclosing_guards` names (`if t: return` puts `not (t)` on what follows;
`rerun.arm_guards`), S3 going on from that `if` (`early_exit_if`): check_output_file_metadata's arms 200 / 209 after
the return at 181 the pass took are kept off by `not (self.job_status in [...])`.  S4 then stops at "one name the
guard reads" (it says "reads []"): it follows bare names, and this guard reads the attribute `self.job_status`, bound in
`__init__` (48, `self.job_status = self.job.jobStatus`), which its walk in the function does not reach (s3a,
MJ-transferring-stuck on records-cut; the only such S4 in the four sets).  An arm in an `except` handler has
no guard to show false -- it is reached only where something above raised -- and S3 stops at "a guard the passes made
false against every arm (none shown against arm N (in an except handler))", the need it could not meet, not a claim
(parse_job_output_report 820, MJ-merging-stuck on records-cut, 7a05464).  Since 2026-11-04 such an arm is kept off
where every pass's rows show its `try` raised nothing (`rerun.raised_nothing`): a row in the try's body with nothing
after it there that may leave (`rows.may_divert`, as `must_rows` reads what follows a row), no loop between, and a
pass that is one call.  Every arm so kept off, the branch is excluded, and a fork counts it neither an end nor a stop
(setupper_atlas_plugin's run 212: row 206, its try's last statement).  `may_divert` does not see a subscript or an
attribute that raises, as `must_rows` does not.  And a
pass that leaves a loop at its terminator is read as leaving at that exit: setupper's assign_dispatch_data_blocks
walks `self.jobs + [None]` and leaves at 324 (`if job is None: break`) after every job, so S2's "left by 324" and S3's
{'job is None': True} are the call's, not the key's iteration (the investigator's round 2, 2026-10-31).  Neither
gives a wrong answer: S3 stops.  A pass whose judgement excluded every candidate, the arms and the exits alike, took
none of them (`rerun.took_none`, 2026-11-04): it ran to its end or left by a raise in what it calls, and S2 used to
stop at "which way pass N went" (setupper_atlas_plugin's run, whose one arm 212 its row 206 excludes).  S3 then has
no exit's path to settle a guard, and reads the arms' guards in the rows the passes printed only (`_ways_printed`).
setup_jumbo_jobs's pass took none only because `rows.must_rows` gave its `if len(self.jumbo_jobs) == 0: return`
(1967) the "start" after the `if` (1968), which only the other way prints; since 2026-11-04 a `return` or `raise` has
no row after it, and S2 takes 1967.  S3 then reads `not (len(self.jumbo_jobs) == 0)` false against its three arms,
and S4 stops at "one binding of len in every pass": it reads the builtin the guard calls as a name to bind, and not
the attribute (MJ-assigned-stuck, MJ-defined-stuck on m-cut2).

*Shows:* stopped: "the if whose test is '<guard>'" for a guard with no test above the arm; a marked guard in an arm's
"needs [...]" and never in "false in the passes".
*Revisit:* when S3 must go on from such a guard: the map would record each entry's place (its `if`'s line, or the
replacing write's, and for a callee's test the method and how its names map to the caller's); for an `[at N]`
entry, when a reader holds a name's value at a line rather than for the whole pass.  S3 to read enclosing_guards and
to say its stop as the need it is (promised to the map, 2026-10-31); a loop's terminator, when S2 reads a key's
iteration rather than the call.

*Changed (P105, 2026-11-23, the investigator's u26a NT-aborting-late / MT-aborting-late 1; the map's BG, a4a508c):*
where every pass ran none of the arms and none showed the way it left, S3 settled nothing by the exit ("settled by the
exit taken: {}") and stopped with none shown against arm 197.  TaskCommandoThread.runImpl's passes may have left by 121
or 211 (207 on pin d), and the map's ExitKeeps put 121 off the loop at 123 a pass is one turn of.  Where that leaves one
exit (`Rerun._one_way_left`), every pass is read as left by it, through the map's tests of the ifs holding it
(`ExitKeeps.tests`; one in an `else` negated): 211 sits in 149's else, so `pandaIDs == []` was false, and S4 / S5 read
pandaIDs from getPandaIDsWithTask_JEDI's call and the printed `len(pandaIDs)`.  It is read, not shown (the harness on
the notice), so the line and every END after it say the premises: the turn's other ways out the map lists that the
passes do not rule out (`_other_ways_out`): a `FallOff` of the turn's loop -- past 136, the loop at 136 run out where
148's test was false in its last turn -- ruled out on a pass whose rows lack one of its prints or whose printed values
make one of its tests false (351's way, in 131's else, against 129's printed command; its prints spell as 133's and
239's, so rows alone do not), and an uncaught exit (112, 113).  The hand rules the fall-off out by 145's absence (the
place setting tmpStat to failed, after its print, did not run: P52's reader), which is not read here.  A fork's
branches now each start from the fork's `rests`: P105's premise taken on in branch 1 was said by branch 2's END too.
Measured (x44, against tree-QX44): no run of the 57 reaches it.  qo1's NT-aborting-late (x44s) goes from STOP S3 to
END "a legitimate wait: pandaIDs emptied at 09:09:35 and the value moved at 09:14:14 -- next: why the last job waited
on held running", resting on the premise (the hand's u26a steps 2-4); MT-aborting-late (x44d) from STOP S3 to STOP S5,
getPandaIDsWithTask_JEDI's rows per pass not in the rows file (asks 3 -> 4).

*Changed (Q2, 2026-11-30, the 12 STOPs with every hand stage ok, NT-running-late 5, delegated design):* S3 read the
rows a pass printed only where every row printed once (`_ways_printed`: one call that went round no loop twice).  A
bulk pass over many tasks had none read: prepareTasksToBeFinished_JEDI's, marked `vo=... label=...`, turns 3854's
`for jediTaskID in jediTaskIDList` once a task.  NT-running-late's passes before the one that moved the row stopped
on "a guard the passes made false against every arm (none shown against arm 3968, 4032, 4063)".  The hand (stage 3)
reads the key's turn: 3940 printed 'done set only scout data for jediTaskID=<key>' under 3938's `jediTaskID in
set_scout_data_only`.  3938's else holds 3964..3971, and the elif holding 4032 / 4063 negates 3914's test, which
3938's test makes true.  Three parts now read it.
(a) `_key_turn_ways`: in one call (a row in no loop printed once at most), an arm in a loop the pass may have gone
round more than once is read with the tests of the rows of that loop the pass printed with the key -- where the map
keys the arm's written row by an expression of the loop's target (a name with row written, a column of the key, in
`Branch.must_names` or `after_prints`: P36's 4076), and the row prints the key in a hole of that expression.  Those
tests held in the one turn the arm could write the key's row in.  They are read per arm, not into what settles every
arm: an arm outside the loop is not in that turn.  It rests, as `keyed_loops` does, on the key being once in what the
loop goes over.
(b) `_one_deciding_test`: where the nearest arms' false guards differ in text, and one settled test alone makes a
guard of each false, the guard spelling that test (or its `not (...)`) is the one guard (rule 21).  The arms it
covers are said so, not as "not followed": 3968's `not (jediTaskID in set_scout_data_only)`, and 4032 / 4063's
`not (<3914's test>)`.
(c) `_held_by_one_add`, S4: a guard false where it says a membership held (`not (x in S)`, `x not in S`).  The map's
GuardFrom for S gives one source, made empty outside the function's loops, one change -- an `add` -- and nothing
handing it on: that add ran with the value, under the tests its statement runs under (`GuardFrom.at_conditions`).  An
END: set_scout_data_only, made empty at 3700, gets a value only at 3763, under `totFinished >= 1 and walltimeUnit is
None` (the 'reset in running' way) among others; why those held is not read.  Membership is by value, so the add ran
in the turn whose value was tested, whatever the names spell.
Measured: q2m (tree-QX101H = the map's x101 + this) against qgx (x101 + 14ca60e), 69 runs, 5 changed:
NT-running-late STOP -> END (branch 5: S3 -> S4's END on 3763's add); MT-scouting-late STOP -> END (branch 4, pin d:
3761's add, 'reset in scouting' -- the hand's stage 4).  assign_dispatch_data_blocks's arm 379 (MJ-defined-stuck,
MJ-assigned-stuck, NJ-defined-stuck): 387 printed the key's PandaID after 378's `chosen_panda_queue is None` was
false, so S3 names that guard and S4 stops on its five bindings; the cases' last lines are as before.  The asks are
the same.  END 48 -> 50, STOP 21 -> 19; no END becomes a STOP.

### K41. P reads the arm's own function's rows, by what a call is handed, and a positive says the arm ran

P (`printed.py`) reads a run against the arm's own function only.  Of the 103 pairs of possibilities the
investigator read in the possibilities task (round 1, 2026-10-30), the print that tells them apart sits in the arm's
function for 96 and in a function it calls for 7 (doBasicPostProcess's getTaskStatus_JEDI 2596 and
get_event_statistics 4633 in task_standalone_module; archiveJob's check_fine_grained_processing 1945): those are not
read.  What a call changes is read from what it is handed -- by name, and below ``self`` by
chain (`printed.self_effects`, the core's (c)) -- so an object stored elsewhere earlier and changed through that alias
is not seen, nor is a local bound to the target's object in the walked function (``job = self.job`` then
``job.jobStatus = ...`` binds ``job.jobStatus``, not the target).  (c) resolves ``self.m()`` with the map's
``calls.Types`` (the class, its corpus subclasses, each along its order): a base outside the corpus listed before the
class in a subclass's bases, defining the same name, is not seen.  The second P (the core's (d), `printed.Reaching`)
rests on the candidates being every writer of the observed value: on a map without the writers of a value known at
run time only (RD, codemap-rd), a call that writes the target from such a value is not seen.

A positive says the arm ran in the run.  Where the value or its row is written by a later call of the pass (for a
status the map's `HistoryPair`, reachable and not taken; for an attribute set in memory, the call that stores the
object), a test in the callee can refuse the write and the caller go on unaware: ContentsFeeder's
updateTaskStatusByContFeeder_JEDI writes nothing where the task is locked by another process or its status is not one
for contents update (task_complex_module 1324-1331), and the caller's print after the call reads the same.  On
x13xiiC2m (the 65 texts, the attribute 60, MT; 2026-10-31), of the 14 arms judged positive, 9 are DB proxy methods that
write the value with their own statement (5 of them leave the history row to a later recordStatusChange or
record_task_status_change); 2 are stored by the adder's updateJobs -- process_job_report 441 (32 texts) and
adder_atlas_plugin execute 170 (6), whose runs print rows only after updateJobs returned success; 2 by TaskRefiner's
registerTaskInOneShot_JEDI -- runImpl 211 (14 texts) and AtlasAnalTaskRefiner doRefine 260 (1), where a refusal prints
"failed to register the task to JEDI in a single shot", in none of the 14 runs, an absence P does not read; and
doBasicPostProcess 114 (endTime, 1 text) by updateTask_JEDI, whose result it does not read: one arm in one text that
no row can tell.

An attribute's END at H3 says what it leaves unread of the value reaching the row (`_store_unread`, by the map's branch
of the arm).  An attribute arm: "its row is written by a later statement or call, which is not read", where the map
has no store of it to name -- insertNewJob's own INSERT at 3180 is not read either, though its run prints 3199 after
it.  An SQL arm (the map's `not_an_attribute_arm`) read on its caller's run whose own function catches the statement's
exception (`handlers.leave`): "its statement's failure is caught in f (except at N) and the call returns" --
setSuperStatus_JEDI, which updateTask_JEDI calls without reading what it returns.  Neither says more: an SQL arm on
its own run, a stop, an END with no arm, a status's END, an arm the map has no branch of.  The END is an answer as
before.  The handler's line is said, not handlers' class: setSuperStatus_JEDI's `dump_error_message(tmpLog)` passes
the tagged logger as an argument, which `run_loggers` does not count, so its handler reads UNTAGGED.

*Changed (P58, 2026-11-20, the investigator's NR-J-7425097753-nInputDataFiles 3; the map's `Branch.accumulated`,
codemap-xlv f6b45d8):* where the END's arm sets the column to a start that statements after it add to per element of
a loop, and the map reads the per-element condition as atoms on one class, the END counts it over the rows file's rows
of that class linked to the row (`_counted_over_linked`) and says whether the count is the observed value: correct_lfn's
1343 `= 0` and 1350 `+= 1` for each `tmp_file in tmp_job.Files` with `tmp_file.type == 'input'`, over the job's three
FileSpec rows (log, output, input): 1.  The loop is read as those rows (a premise said); the condition's terms the map
holds as no atom (`dataset.startswith('ddo')`, `lfn.endswith('.lib.tgz')`) are not read.  A dump before f6b45d8, atoms
over several classes or with another test than == and !=, or no linked rows: nothing is said.  Since CDF-2 (codemap-xlvii
61f7ad6) the atoms may hold read atoms, tests on a value the function read with no class (`maxAttempt > attemptNr`);
they are left out of the count with the terms not read (2026-11-22), so one of them no longer silences the count.

Measured as km1 (this on pm1's tree: codemap-xxiv bf88f71 + K60 + K61 + K62, dump x13xxivXm) against pm1:
- No run crashed; the asks and rows_asks files hold the same lines.
- 32 of the 144 cases move, all MR-* of m-cut2: 27 in out.txt, 5 in result.json alone (the END's store record
  empty: an SQL arm on its own run).  The attribute 60: 15 (11 in out.txt).  The 65 and MT: no file moves.
- No outcome's kind, code or step moves, so the answers by question stay 31.  40 END lines take the attribute arm's
  phrase, an ended arm's inside a one-of among them; 4 take the caught statement's (superStatus, except at 942).

*Changed (P57, 2026-11-21, the map's RWP-1 `bamboo.codemap.saves.row_saves`, codemap-xlvii a29fdbe):* an attribute
arm's END names the writes the map says save its column on the row, in place of "a later statement or call, which is
not read" (`_row_saves_said`): the arm's own function's statement (insertNewJob's INSERT at 3180 into jobsDefined4), or
a caller's or callee's holding the object, with the way the object reaches it (kept, or handed along calls; the
shortest said, and how many).  A write of the changed fields saves the column only where the arm's value changed it,
said as a premise; one taking the field back out before writing is said apart, and where every write does, the END
says none writes the column.  One function's several save lines are said together, and which of them the run passed
is not read; several functions are said as one of them, which one the run took not read (the run's prints would tell:
not asked yet).  The ways of the object the map does not follow (handed to a call, kept in what it was handed, too
deep) are counted with the first; where the map names no save but such a way, K41's sentence says where its reading
stopped.  A dump without the reading, or no save and no open way: K41's sentence as before.

Measured as p57m (the 63 cases of T138 whose END is K41's attribute sentence; base: the map's tree-rwp with 10bffb1's
querier, new: with this; dumps x18ad and x18as), then p57c and p57d on the reworded querier:
- No run crashed; the asks and rows_asks files are the same; result.json moves in the END's store record and the
  querier's inputs only.
- 84 ENDs in 60 cases name saves: one function's for 64 (15 with every way of the object followed), one of 4 to 7
  for 20 (JobGenerator's arms: TaskBuffer's activateJobs, keepJobs, ... reached through setupper).  69 leave ways
  unfollowed, most "too deep" at JobGenerator doGeneratePrePro 2230 and "handed to a call" at TaskRefinerBase
  extractCommon 139 (its JediTaskSpec setters).
- 3 cases name no save: NR nInputDataFiles (correct_lfn 1350's `+=` on a loop element, which the map does not read
  yet: RWP-2), NR computingSite (assign_dispatch_data_blocks 398 hands the job to checkJobDestinationSE) and MR
  inputFileType (set_input_output_file_types 1137 keeps it in what it was handed); they say where the reading stopped.

*Changed (P57's narrowing, 2026-11-22, walk w5's W5-c):* where the END is at the pass of a history row, the saves are
narrowed to those reaching a writer of that row (`Rerun._row_writers`): an arm writing its value whose row
precondition admits the state just before it in the row's status history, or, the row being the history's first, an
arm making the row; a save reaches one by its own function, the one it flushes into (`flushed_in`: activateJobs'
803 -> activateJob), or as one of the writer arm's own saves (the map's row_saves of the status at that arm:
doBasicPostProcess sets a task 'done' and updateTask_JEDI's 1484 saves it -- NR-T-53655760 modificationTime's one
save, which a first build said reached no writer).  NR-J nInputDataFiles' 'activated' at 01:32:24 follows 'defined' (Setupper's pass: correct_lfn's
object INSERTed by activateJob at 86), so of activateJobs, keepJobs, storeJobs and updateJobs only activateJobs:803
stays; NR-J cloud's 'pending' is the history's first, so the saves reaching insertNewJob stay (its 3200, and
storeJobs' 455 -- the bulk way's executemany at 3732 that ran is asked of the map, X / Y).  Where none reaches a writer
the saves stay, said with the writers they miss.  Not read: which caller hands activateJob a 'defined' or an
'assigned' job (asked, W): after 'assigned' the 'activated' row is an activator's copy, the value saved in the
'assigned' pass.

*Changed (P87, 2026-11-22, the investigator's u24 NR-J cloud; walk w5's W5-c; the map's 959abb7):* the map marks a
hop's save that does not run on its way: `RowSave.ruled_out_at`, the first call of the way the handed constants shut
(storeJobs' 455 past bulk_insert_new_jobs' call), and `RowSave.ruled_out`, the write itself ruled out by them
(insertNewJob's 3200 under `if no_late_bulk_exec:`).  The map says these and does not drop them; `_row_saves_said`
drops them before the history narrowing and says them apart ("ruled out on the object's way: ... (P87)").  A
statement stays where any of its ways stands.  Where every save is ruled out, the END says so and that the write that
saved the row is not read.  The bulk way's executemany at 3732, the write that ran, is the map's X (KeyFrom.deferred),
not built yet.

*Changed (P87a, 2026-11-25, the map's X, RowSave.deferred / run_by; walk w24, the investigator's u25a
NR-J-7425287514-VO 3):* a statement the function stores to run later is said with where it is stored and its runner --
insertNewJob's 3202 into extracted_sqls['job'], run by bulk_insert_new_jobs' executemany at 3732 -- apart from the
same function's statement run in place (3200): an END whose saves hold both names both, "which one this run took is
not read"; one holding the stored save alone (NR-J cloud's bulk way) names the runner that wrote the row.  *Not read:*
which of 3200 / 3202 a pass took.  The map holds KeyFrom.out_on (3200 out on bulk_insert_new_jobs' call 3697, 3202 on
storeJobs' 455), but keeps the way TaskBuffer 455 <- JobGenerator 845, which JobGenerator's bulk_job_insert=True
(855) rules out, so both stand for a JobGenerator pass (walk w24); and the pass's own prints (3564 printed, 3560
under `if no_late_bulk_exec:` not) need the tests enclosing a print, which the map does not record.  Both are asks
of the map, held while only the querier and the investigator work.  Measured on x65 (the map's 10b479f; 40 s cases, 17
d cases and the side sets): three ENDs move, NR-J-7423807701-cloud, NR-J-7425287514-VO and
NR-J-7424719827-prodUserName, each now naming 3202's store and its runner; no other line moves.

*Shows:* H2's verdicts: P's reason, and "read with the other verdicts: a call reaching no writer of '<value>' left
standing does not write it" for a positive of the second P; an attribute's END, the writes saving its row or what it
leaves unread of it.
*Revisit:* when a pass's runs of a called function's log are read as the caller's (K21's join, inside the call); when
the map holds a call's write conditions; when RD lands; when the map follows the saves' open ways, and when a run's
prints are asked for which of several saves it took (P57).

### K42. A record two rows print alike proves neither, of one function or of two, and rule 6 reads a caller's guard on any object of the class

`rows.Seen.proven` counts a record only where the function reads it with that row alone (`Seen.unambiguous`, after
`rows.claim`): activateJob prints its files' UPDATE alike at 92 (in the arm that activates) and 124 (in the one that
does not), and such a record had made 71 positive (the investigator's round 2, 2026-10-31).  The record proves
neither row even where the other's path is ruled out on its own, or its place in the run rules the other out:
parse_job_output_report prints "parse_job_output_report end" at 750 (before the early return 751) and at 966.  On
records-cut (out/pv1) MJ-merging-stuck and MJ-transferring-stuck lose 967's positive, though 751 is excluded by rule 4
and the record follows rows 869-873, which 750 cannot follow; those branches stop at S2.

Nor does a record another function of the dump prints whole (`rows.whole_writers`: a row of its `function_prints`
the map reads the record as, mark and message anchored at both ends, `trace.reads_whole`, in the run's log):
`rows._seen` places it with no row.  `rows.claim` sets only the functions it is given against each other, and a
sibling plugin that writes nothing the question asks is not among them.  AtlasProdTaskRefiner.doRefine prints
"start taskType=..." and "done" (107, 174) under the mark AtlasAnalTaskRefiner.doRefine prints them with (205,
280), and the two had made AtlasAnal's doRefine:260 positive by `rows_around` in MR-T-53344406-reqID, a run that
printed "refining with AtlasProdTaskRefiner" (q1, 2026-11-03).  On r1 it is unexamined: no pass of it holds a
record of the key.  Read on samples from the map's rows, it was the one of q1's 33 positives by rows (out/ra); the
measure found a second, which samples cannot show: runImpl's "start" (138), found by search, had read AtlasAnal's
"start taskType=anal" (doRefine 205, called at 284) as its own, and with 282 made runImpl:284 positive in
MR-T-53351604-splitRule.  It is kept now: the callee's line that does show 284 ran is not read (K41).  A row the map cannot read whole (`reads_whole` None: no capture,
or a mark its logger may write that the map did not read) does not count: PostProcessor.start's "done" and
TaskRefiner.start's "start" have no prefix for that reason, and counted, they would take every "done" and
"start" of their logs, "doBasicPostProcess done with taskStatus=..." (122) among them, which they cannot print.

A record is not even found by a row the map reads it as not whole where another row reads it whole (I-5,
`rows._whole_first` in `rows.seen`; tmaeno's OK 2026-11-17 23:1x): a pattern is searched inside the text, so
ActivatorThr's 863 `{PandaID} skip since {scope}:{lfn} is missing` was found in ActivatorWithRuleThr's 963 lines
`... is missing with rule`, and U2 read the four 963 records of MJ-assigned-late as ActivatorThr's passes too: its
D-4 reason said "printed 863" (e5d4b50).  Placing alone (above) did not stop that: rule 4, D-4 and the cutting of
passes read what a row finds (`Seen.present`).  A row that cannot say (None), a record the search cut, and a record
no row reads whole are as found: where the map guesses a hole's class wrong (updateTask_JEDI 1483's `{sql}` read as a
token until the map's HTB, codemap-xliii), the row the record is really of reads it as not whole and loses it only
where another row reads it whole.

`line_writers` reads the same rule across functions.  A function is not a writer of a record when every row of it
that finds the record reads it as not whole and another function's row reads it whole; a record the search cut is
as found (`rows._read_writers`, which fills `whole_writers` too).  Without this rule, once the table read K53's
lines, ActivatorThr was a writer of 963's records, and `_rows_shown` set aside four of ActivatorWithRuleThr's twelve
runs in NJ-assigned-stuck and two of four in MJ-assigned-late as "no record only it prints" (try bJ4t).  Measured
in bJ4m (the seven T-late cases I-5 moved): every record a row lost was found inside a longer line the other row
reads whole, and the lost row reads it as not whole even with every hole taking any characters: `'start'` inside
`start {1}{iTasks}/... jediTaskID=...`, `'done'` inside `done new status=...`, one T_TASK UPDATE inside another, and
`_read_task_with_unprocessed_inputs`'s SELECT inside `_check_task_with_unprocessed_inputs`'s.  Their conclusions are
unchanged; only the way to them is written differently.

Rule 6 (`which_ran.rewriter`) solves the callers' guards too (`callers_guards`) and reads `<x>.<attr>` in them as the
key's object whatever x is: archiveJob 1783's `job.jobStatus == 'finished'` tests the merge job, while
updateUnmergedJobs 1236 writes the jobs it merged.  On records-cut before pv1 it excluded 1236 in MJ-merging-late (the
key 7390523881, the merge job 7390910703).  With the row's second read run by run (pv1) the env no longer settles
that guard there and 1236 is positive; the defect is not fixed.

*Shows:* "row(s) [..] print only on a path through it" names only rows a record is read by alone, and that no other
function prints whole; "rule 6: reached only when <x>.<attr> is already ..." with a caller's guard.
*Revisit:* when an ambiguous record can be given to the one row the run's order or another rule leaves (P's order
check reads rows read alone too), or to the one function the run's other records leave (the map's JD: the
factory's dispatch, read with "refining with <class>"); when the map reads a row whole where its mark is not read;
rule 6, when the map says which object a caller's guard tests against the callee's
argument.

### K44. A row shorter than MIN_PROOF proves only as its whole message no other function can print there

`rows.Seen.proves` reads a record found at fewer than `MIN_PROOF` (8) literal characters as proof of its row only where
the record's message is the row's text whole and no other function can have printed it there (`rows.line_writers`:
a row of the dump's `function_prints` whose map pattern is found in the text, whose prefix stands where the line
starts or which has none, and whose lines can land in the run's log).  "start" inside "restart", a traceback another
function prints with the caller's logger, a record the search cut, or a row whose map rows carry no prefix proves
nothing below 8 characters.  A row of holes alone is not counted as another's line: it can print any text at any
length, which MIN_PROOF does not read either.

On M cbe29b6's map this proved no row of the DB proxy logs: activateJob's "start" and "done" under
`activateJob < PandaID=... >` (the harness's to-querier-74, MJ-assigned-late) could also be the lines of 5 methods that
print the same words there, whose rows the map gave no prefix because each makes its logger with different marks on
its paths (calculateRWwithPrio_JEDI's two `create_tagged_logger` calls with two tags; 91 rows with a pattern in the
DB proxy logs).  Since xvi the map gives a print row per mark (PFX), and those two words have activateJob alone as
writer there: MJ-assigned-late and MJ-defined-late go past H2 (the analyzer handover's out/xvit).

A DB proxy method's mark is the name its `comment` gives (`create_tagged_logger`).  On the pin, 12 of the 474 methods
that call it pass a comment naming another method.  S1 reads a run as a mover's by that name (`of_mover`), so their
runs are not read as their own, and updateTaskModTimeJEDI's (`updateTaskErrorDialogJEDI < <jediTaskID=N> >`) are read
as updateTaskErrorDialogJEDI's.  The rows are not misled: the map's prefixes tell those two tags apart, and
configurator_read_panda_sites's mark, the same as configurator_read_sites's, makes both its writers.  panda-server
fixed the 12 comments (tmaeno/panda-server 4f89a3d7, 2026-10-31); no release holds it yet.

*Shows:* a short row's record among "row(s) [..] print only on a path through it"; else the row is kept, not positive.
*Revisit:* when production runs a release with the fixed comments (the records keep the old names until then).

### K45. A late value's mover is read over its own passes before the move, and no further back

Where the run that moved a late value on is of a mover that takes the row by its key -- no statement of its own
selects on the value (L2's statements) -- why it moved it only then is in its own passes before (judgement 4,
`Rerun._late_passes`).  Its logs are asked from the stay's start to the move for its marks holding the key
(`key_marks`), as F3 asks a writer's life; a bare key over hours takes every listing of a DB proxy's log.  S2 reads
the passes that end before the second the statuslog shows it moving on, and S3 what kept them from moving it.

- A mover whose mark holds no key (`setCloudToTasks_JEDI`'s time) is asked by the key alone (tmaeno: "B", 11-01):
  a pass of it that prints no line with the key is not found, so finding none rules nothing out.
- The second is the statuslog's, the database's clock, against the log's: a pass of the same second as the move is
  read as the move's.
- With no pass before it, the delay is in what calls it on the row: U1 reads its callers' passes before the move
  (K55), whether or not every line of its runs holds the key -- a caller's pass that called it there finds a pass of
  it its own mark did not.  Where the map lists no caller of it, or the window is not known (the door over files),
  none found is said: "none from" where every line of its runs holds the key and the window was searched whole in
  every log of it, else with why it may still have run.
- The other writers L2 lists get judgement 3 (K15); one that ran in the window and did not move it is said, not read.

*Shows:* "no pass of <func> took the row from <since> to <t>: its callers' passes there are read", then U1 and U2
(K55); with no caller listed, "STOP S2: a pass of <func> before the one that moved it on at <t>: none from <since>,
asked <how> -- the delay is in what calls <func> on the row, not followed here", or "...: none found from <since>,
asked <how>, and not ruled out: <why>", code K45; else S2's and S3's lines over the passes.
*Revisit:* with K55.

### K55. A mover that did not take the row is read up its callers, two hops, by their runs of the key

Where no pass of a mover took the row in the window -- a late mover's passes before the move (K45), a mover's passes
in a stuck value's window (S2), or a statement of a late mover's own that took the row only at the move (L2's
judgement 1) -- what kept it off the row is in what calls it on the row.  U1 reads the callers the map's
`called_from` lists for it, each on its own (a fork, as S1's movers), and U2 one caller's passes on the row in the
window, as S2 reads a mover's, its calls into the mover the arms.

- The caller of an entry (`outer -> inner`, the inner the call into the mover) is, of its two hops inner first, the
  first whose run marks hold the key (`key_marks`), else the first a row of which prints a key column (asked by the
  key alone, as K45's mover whose mark holds none), else the innermost that prints, which stops: its runs print no
  key.  A facade (TaskBuffer's, JediTaskBuffer's) prints nothing, and a plugin's dispatch (doPostProcess,
  doRefine) marks no key; the caller behind it is the one a run shows.  Their own way to the inner call is not read:
  on pin m the 11 such calls of the 19 movers first read have no guard.
- Every pass of the caller on the row took another way: S3 reads the guard of its call, the statement the map's
  `call_statements` picks for the hop (two on the line with different guards are not read), with the pass's values.
- A caller with no entry row is read on its runs whole, as S2 reads a mover's (K47): ContentsFeeder's
  feed_contents_to_tasks prints under one mark of the task on a machine for hours (1621 records, 08:26 to 03:34 the
  next day), and U2 judges that as one pass.  Where such passes differ, U2 stops on which way one went; were they to
  agree, S3 would read several calls as one.
- A pass of it called the mover there, and no pass of the mover holding the key was found: the mover's run inside the
  call is not read (a mark holding no key: setCloudToTasks_JEDI's, doBasicPostProcess's), and it stops.
- No pass of it on the row: it did not run on the row only where the window was searched whole, every log of it was
  asked and every line of its runs holds the key (its marks do; one asked by the key alone rules nothing out).  Then
  U1 goes up once, from a caller at hop 1 to its callers at hop 2 the same entries list; past the two hops, or for one
  at hop 2, what makes it run on the row -- its own selection (a poller's SELECT, a message), or a caller further up
  -- is not read.

*Shows:* "U1 what called the mover on the row" with each caller, its hop and how it is asked; "U2 which way the
caller's passes went on the row", then S2's lines over its passes and S3's over its call's guard; or "STOP U1/U2:
..." with code K55.
*Revisit:* when the map lists more than two hops, or a facade's guard is read; when a mover's run inside its caller's
call is read by the caller's pass span (its mark's own strings, no key).

*Changed ((C), 2026-11-13, out/gm/qk-design.md):* where the caller's passes that moved the row are handed parts of a
worker's list, an agent's own selection is read before the stop (`agents`, `Rerun._agent_cycles`): the map's entry,
field and parameter records lead from the caller to the selecting call in the agent's loop (PostProcessor.start's
getTasksToBeFinished_JEDI); the agent's lines around that call hold no key and are asked by the literal they share
(" tasks") on every machine over the stay; each moving pass belongs to its machine's last selection for the row's
label before it, and the selections between two takes are read against the selecting function's lock
(`lockedTime<:timeLimit`).  It stops as before where the selections before the first take did not take the row (why
is not read: MT-toabort-late), where one machine's cycles overlap (TaskRefiner's on aipanda084), where the cycle
lines carry no mark (ContentsFeeder's, K70), or where the list is not made of a local.  One process per machine and
label is a premise its lines cannot show (two whose short cycles take turns overlap nowhere), and a message
processor's way in is named, not read.

*Changed (P8, 2026-11-19, the investigator's u1 NT-toincexec-late step 3 and u2 NT-breaking-late step 5, delegated
design):* the END says two more things, read from the records, with no reading of the code's list hand-out.
- A machine with no selection for the row's label from the stay's start to the first take is named
  (`agents.idle_cycles`).  Its cycle printed a line before that span and its next line after it, nothing between: it
  was in the agent's calls in its loop between those two lines' rows.  PostProcessor's cycles on aipanda081, 087 and
  089 were in prepareTasksToBeFinished_JEDI for about 10 minutes while six machines selected.
- Between the selection's return and the worker's pass on the row, the worker's passes on other rows on that machine
  are said (`Rerun._worker_before`), each other key's records one pass.  They are asked by the worker's run mark's text
  before the key's hole, on that machine alone, over those seconds; an ask no record answers is kept, with no stop.
  TaskCommando on aipanda089 got 5 tasks at 16:16:36,033, and its pass on the row began at 16:16:45,041.

*Changed (S3, 2026-11-21, batch S, P61; the investigator's NT-ready-late 2):* where the worker's list is made at several
places (C1 read none) and every one is what one selecting function returned -- JobGeneratorThread's inputList, made by
JobGenerator.start and two message processors, each of getTasksToBeProcessed_JEDI's return (`agents.selections_of`) --
that function's calls naming the row over the stay are read in the key's records, each run of its mark one call (its
tagged logger's mark holds the call's time; a premise).  Its loop over the rows' keys every turn of which prints a row
naming its target before it can end (`_take_loop`: the row just before each statement leaving the turn early names it,
else the turn's own row -- 3297: 3325 'skipping ... jediTaskID=' then `continue`, else 3330 'getting jediTaskID=') tells,
of a call whose records name the row but hold none of those rows for it, that it listed the row and left the loop
before the row's turn, by one of the loop's exits other than a `continue` (raise at 3518, break at 3525
`i_tasks >= nTasks`, break at 3531 `memory_exceed`): an END, the calls that came to the row's turn named.  Which exit,
and where the row stood in the loop's order (the 'returning N' and 'start ... nTasks=' lines, which hold no key), are
not read.  NT-ready-late: 2245 calls on 9 machines in the stay listed the task and left the loop before its turn;
aipanda084's 13:54:51 call came to it (the hand's take).  MT-ready-late: each of the 25 calls naming the row came to
its turn, said and not read so (why each did not hand it on is another question).  A loop with a way out of a turn
that names nothing, or places handing what two functions returned, are not read, said.
*Changed (S3b, 2026-11-21, the harness's review of S3):* a run of the selecting function's mark may be a call that
returned before the loop -- a peek: JobThrottlerBase's checkWaitingTaskPrio_JEDI runs getTasksToBeProcessed_JEDI with
isPeeking under the same mark, prints the first row of res_list (1945) and returns at 1955, never entering 3297.  A
run is now counted as a call that left the loop before the row's turn only where it went past the function's returns
before the loop, read from the code (`_returns_before`): 3279's `return 0` comes before any call into the listing def
(the def printing its rows in a loop that may return in a turn, `_peek_returns`), so a call taking it printed no
listing line; 3283 returns that def's answer called with a constant True for the parameter whose `if` returns right
after the turn's print (is_peeking), so a call taking it printed one.  A run naming the row in two or more listing
lines, or in a turn row, is counted; one naming it once is said and not counted; a return before the loop read neither
way leaves S3 unread, said.  NT-ready-late: the same 2245 calls, each naming the task in two or more lines.  Asking a
single-line run's 'returning' line by its mark is not built.
*Changed (S3c, 2026-11-21, P61's rest; the investigator's u19 NT-ready-late 2, the harness's shape):* which exit each
call that left the loop before the row's turn took is read on the values it printed (`_left_exits`): for each `break`
of the turn with a test, the rows that tell the test's names (`_exit_rows`) -- one outside the loop printing a name
(3224 'start label=... nTasks=', 3532 'returning '), else the print just before the statement in the loop setting the
name True (3508's 'memory limit exceeds ' before `memory_exceed = True`) -- asked by each call's exact mark and each
row's message head (`_message_head`), one ask per machine over the stay, the strings sorted (the harness's
read_asks wants them so; record.py splits a grep at 1000 strings).  A test the printed values make true names its
break; a name no row prints, its setting print under the call's mark; a call that printed before the loop but nothing
after it, a raise.  The counts are said; calls no record answers are asked and said.  NT-ready-late: 9 asks, 606 to
882 strings each (3 a call), for the 2245 calls.
*Changed (P61's (C), 2026-11-22, walk w4's W4-e; the map's S, x19l):* the worker's list made at several places is read
to the one the calls came from: each call's mark is spelled by one of the callee's run starts (`RunStart.mark`,
holes as `{}`), and that run starts only on the routes its `RunStart.calls` do not rule out (`_calls_placed`):
getTasksToBeProcessed_JEDI's `vo={} queue={} cloud={} pid={} {}` runs (3221 / 3223) start where target_tasks is
left None, on JobGenerator's call at 379 alone, so NT-ready-late's 2245 calls are of the list JobGenerator makes at
402, not a message processor's.  A mark no run start spells, a run start recording no route, or routes leaving
every place or none: nothing said.
*Changed (S3d, 2026-11-21, the harness's rnd17 finding):* a mark is not one call.  getTasksToBeProcessed_JEDI's
mark holds the call's time in seconds and no resource type or peek flag (3214, 3221-3223), so every call one process
makes in one second for one queue and cloud shares it: in NT-ready-late's stay 1632 of the 2245 marks hold 2 to 5
calls.  The premise "each run of its mark one call" was wrong.  Now each mark's lines -- the key's listing lines and
those asked by the mark and the entry's, the break tests' and the after-loop line's message heads -- are put in file
order (byte offset, else line) and cut into calls at the function's entry row (`R.entry_row`: 3224 'start label=');
each call naming the row is read on its own (`_left_calls`).  A mark whose cut puts two 'returning' lines in one call
interleaves two threads: its calls are not told apart, said.  One listing line and nothing after the loop is not told
from a peek (S3b), said.  Where the exits' lines or the entry are not read, or the asks come back empty, the marks are
read as marks, the unit said.  Also fixed: an ask by strings that hold no key (S1's mark head, S3c's exit lines) was
read through `_ask`'s runs, which keep only the key's records -- every answer came back empty; such asks are now read
straight from the logs (`_string_records`).  NT-ready-late on rnd17's records: 2245 calls in 2245 marks naming the
task, 1332 left by the break at 3525 (i_tasks >= nTasks), 904 by 3531 (memory_exceed), 9 by a raise; NT-passed-late:
aipanda088's process that took the lock was replaced, aipanda082's selected again at 14:06:27.

*Changed (P17's second form, 2026-11-20, the investigator's u2 NT-passed-late 4):* where the selections passed over
before the first take, and the take, fit the selecting function's own lock (`agents.lock_of`: `lockedTime < now - W`,
set to the clock by its take), and no take with no pass after was read off a write (`_unrun_takes`), the END's kept
part says so (`Rerun._unprinted_lock`): the lock was set on the row between the last passed selection's start less W
and the take's return less W, by a take that prints no key (getTasksToBeFinished_JEDI's 1628), so which selection set
it is not told; the selections of the row's label on any machine whose span meets that interval are named -- but one
that returned no row -- each with whether the worker ran a pass on the row on its machine after it and before the
take, asked by the worker's marks holding the key there.  NT-passed-late: 75 selections from 14:05:24 to 14:15:17 and
the take at 14:15:36 fit a lock set from 14:05:17 to 14:05:36, when only aipanda088's (got 25) and aipanda082's (got 3)
selections ran, neither followed by a pass on the row there -- the hand's reading.  NT-toabort-late names one
(aipanda091's, got 27), NT-breaking-late five; no ask is added.  *Not read:* why the cycle that set it did not hand
the row on (NT-prepared-late's aipanda088 process stopped and came back under a new pid, P51; the pid's meaning is not
in the map), and the lock read is the querier's own read of the selecting function's SQL text (`lock_of`), not the
map's term tree, which states the same width.

*Changed (W17, 2026-11-21, the investigator's u18):* NT-toabort-late's and NT-breaking-late's selections named were
wrong: the records show the lock column written by another function from the span's start to the take --
lockTask_JEDI's lockedTime at 00:36:12.670 inside the span (NT-toabort-late; the hand's JobGenerator lock and lockTask),
prepareTasksToBeFinished_JEDI's at 03:57:57 after it (NT-breaking-late), so no lock a take set in the span was in force
at the take.  P17 is now not read where L2's timeline of the lock column (`_timeline`) shows such a write
(`_lock_written_by_another`), said.  A passed selection's statement read true then ("... (true for the row then)")
does not rule it out: that rests on the take's lock write, which prints no key, not having run -- P17's own question; a
first build that ruled it out so dropped NT-passed-late's reading too.  Measured on the 6 of the 47 reaching P17
(against b85423e): NT-toabort-late and NT-breaking-late say why P17 is not read; NT-passed-late keeps its reading.
*Changed (S1, 2026-11-21, P17's rest; the investigator's NT-prepared-late 3 and NT-passed-late 4):* why a cycle that took
the row did not hand it on is read where its process was replaced.  The selecting call's runs carry the agent process's
own mark in a hole of their mark -- the hole the map's RunKey says holds a field of the agent's class
(getTasksToBeFinished_JEDI's `pid={}`, PostProcessor.pid, made once per PostProcessor object; `_callee_mark`).  For a
take with no pass after it (`_unrun_takes`), and for each selection P17's second form names as one that may have set
the lock, the take's run and the machine's later selections to the next take (or the move), for the same other holes
(vo, label), are read in the key's records first, else asked by the mark's head (`getTasksToBeFinished_JEDI < vo=`) on
that machine (`_take_process`).  A later one under another process's mark, the take's not seen again, is the
replacement, by the premise already said (one process selects for a label on a machine); one under the take's own mark
is the process going on, and why it did not hand the row on stays unknown.  An ask no record answers is kept for the
next round.  NT-prepared-late: aipanda088's next selection read, at 07:19:27,062 ("skip locked"), ran under another
process's mark than the 07:09:15 take's.

*Changed (A2, 2026-11-15, out/gm/qk-design.md, design A, tmaeno "OK" 2026-11-15):* where no pass of a late mover took
the row before the one that moved it on, and the key each write of its arms takes the row by comes only from rows of
selections on another table the map's `wakers` write -- getTasksToExecCommand_JEDI's 4483 by 4339's
`prodsys_comm.comm_task`, a command row sendCommandTaskPanda inserts at 4038 -- the mover runs on the row when a waker
wrote a row for its key (`Rerun._waker_turn`), before U1.  The wakers' runs of the key are asked over the stay on every
machine; a run wrote where a row of it prints only on a path through the waker's line (`implying_rows`, H2's test); the
last such write before the move ends the branch, with the value a row printed where it is one of the wakers' values,
and the API entry the map's waker routes name where they name one.  None in the stay stops it (K55), naming the system
an inbound boundary says writes the table too (DEFT's PRODSYS_COMM: no log here).  Premises named: that system wrote
none in the stay; the mover's first pass after the write took it (its passes print no key).  Another source of the
key, or a waker's log not searched whole, leaves it to U1 as before.  MT-exhausted-late: a retry command registered at
11:14:16 on aipanda097, the move 7 s later.  The external actor is the chain's end, as a pilot's API call is; what A2
reads is the table between the act and the mover (tmaeno, 2026-11-15).  A stuck value's stay is read alike up to the
window's end, the statuslog's as_of: none in it stops the branch the same way (MT-exhausted-stuck: no command row for
the task from 08:31:31 to 13:58:02); a write in it with the value not moved on is not read here (U1 as before).

*Changed (LKW, 2026-11-21, out/gm/qk-design.md "LKW", delegated design; the map's ExitKeeps / FallOff / GuardFrom of
codemap 1ea7d95):* where no pass of a late mover took the row before the one that moved it on, its way in is read for
a take of a lock row (`locks.lock_take`): an exit of a caller's turn under a test the map binds only to True and False,
that calls on every way a taker whose read of the row has a clock term, where the same turn's pass-through calls the
mover or a caller the map enters it from (add_main's run: `lockJobOutputReport`, `continue` at 123, then
`AdderGen.run`).  The work's runs of the key are asked over the stay on every machine (`Rerun._lock_story`); the first
pass the take went on to that printed none of its ways' prints whole (`locks.ways_of`: its returns, its raises no
handler of it catches, its body's fall-offs) reached no exit the map reads, so none of the lock's releases -- the ways'
callees the lock table's entity names in `updated_by` / `deleted_by`, the taker aside -- ran.  The END (A2's, or its
own where no waker reading ends the branch) names the take, the clock term, that pass, the next one and the gap, and
drops A2's premise that the mover's first pass after the write took it.  VJ-holding-late-7434169533: AdderGen.run on
aipanda097 from 09:53:29,700 printed 105 and none of its ways' prints whole; the next pass, on aipanda098 from
10:03:40,515, came 611 s after it, the lock's ten minutes.  A first pass whose prints cover a way, fewer than two
passes, a log not to hand, a stay not searched whole or an ask no record answers (kept for the next round) leaves the
branch as before.  The ten minutes are not said: `time_limit` comes from a closure's local (add_main's
`lock_interval = 10` at 57), which no ParameterFrom reads, so the END names the parameter only.

*Changed (P45, 2026-11-18, out/gm/qk-design.md "P45", delegated design):* A2 also reads a mover whose writes carry no key
of their own -- no KeyFrom of them has a source, and one keeps the object it was handed -- by the selections on another
table whose rows the map's `crosses_to` hands to the mover or a caller of it within two calls (`agents.crossed_readers`;
a selection keyed by the object's identity reads by the key and gives none): listJobOutputReport@2401's rows reach
process_job_report, whose AdderGen the Adder's parse_job_output_report keeps the job of.  The wakers read are the
inserting ones, the map's `insert` and its new `born` (codemap-xliv: an INSERT whose new row a poll's terms take,
Job_Output_Report's three).  The END names the premise: that the key is a row the selection gives is read from
`crosses_to`, not from the arm's KeyFrom.  Every waker's logs are asked before the branch stops, so that one record
round answers them all (before, A2 stopped at the first waker whose logs the records lacked: Job_Output_Report's
three would have taken three rounds).

*Changed (W14, 2026-11-18, the investigator's u11, P68):* where U2 reads a caller's passes by its callees' runs
(`_call_tied`), a run of the mover inside the run that moved the row (L1's, `result["moved_by"]`), on its machine within a
second, whose function is another caller of the mover one call up (the map's closure on the mover's own name), is that
caller's call and is left out of this caller's passes, said: NJ-merging-late's archiveJob runs on aipanda099 at 05:05:11
lie in updateUnmergedJobs' run and are not killJobs'.  The premise that a callee's run is the caller's call (how many
other functions reach it) now covers the mover's own runs too.

*Changed (P13, 2026-11-19, the investigator's u3 MJ-assigned-late 1, delegated design):* `_call_tied` also reads a
callee whose runs are marked by a column of a row the rows file links to the key's (`_linked_marks`).  Two conditions:
the column is not that class's identity, and the callee's own statements select rows by it (the map's read-site keys).
The callee's result must also flow into the caller's call of the mover (`result_reaches`, through the map's
`bindings` and `call_bindings`).  Such a callee is asked by the linked rows' values of the column, by its mark's text.
Activator.run's updateInFilesReturnPandaIDs is marked `dataset={}`, the job's files' dispatchDBlock; its result
panda_ids goes through peekJobs into activateJobs at 81.  Where the pass that moved the row ran that callee before
the mover, and of the mover's callers only this one's calls reach it, a new END says the moving pass was this
caller's (`moved-by-the-caller-through-a-linked-callee`), next: what called it.  MJ-assigned-late now asks the two
dispatch blocks (the records the hand cites hold 13:33:45,782 on aipanda082).  Measures p13m-p13p: a task's linked
jobs' PandaID (350 asks on NT-ready-late), a site looked up for its power, and a label's job statistics were each asked
before the conditions were added.

*Changed (P74, 2026-11-20, the investigator's u15 MJ-assigned-late 1, delegated design):* after that END, what called
the caller is read (`Rerun._linked_caller_up`).  The value is the linked one whose ask found the callee's run in the
moving pass (MJ-assigned-late's job has two dispatch blocks).  The caller's callers by the map's calls are each asked by
that value on the pass's machine over EDGE either side of the pass's start.  One caller with a run there, of its own
mark, printing the value and running when the pass began, started it: Activator.run's callers are DDMHandler.run
(called by the DDM callback's process_dataset_callback alone), Closer.start_activator and AtlasAnalWatchDog's
doForWaitingJobs; DDMHandler.run's mark `<vuid={} site={} name={}>` holds the dataset name.  A caller with no log to
hand (Closer.start_activator prints nothing) is not ruled out, said.  Two callers with such runs, none, or asks the
records do not answer (kept for the next round) leave "next: what called" open.  MJ-assigned-late asks
panda-ddm_handler.log and panda-AtlasAnalWatchDog.log on aipanda082 by the dispatch block (two asks).  *Not read:*
whether the message the callback processed came from outside PanDA (the map holds no inbound message boundary; asked of
the map with P47).

*Changed (P73, 2026-11-20, the harness's T check, 42 of the 115 held asks):* `_call_tied` took every function the
caller's calls reach.  WorkerThread.run's `self.runImpl()` at 193 is a call to each of ten agents' runImpl in the map,
so a TaskRefiner thread's caller asked JobGenerator's brokers', setuppers' and splitter's logs for the task over the
window (NT-staging-stuck, NT-scouting-stuck 19 h, ...).  At the lines the caller calls the mover from, a call to another
target of the name of one reaching the mover is now left out: one dispatch's other classes
(`_callees_by_line(toward=)`).  P13's `_others_reaching` reads the other callers the same way.  The caller's calls at
other lines stay.  Measured (p7xm, 25 cases reaching it): WorkerThread.run's callees 105-107 -> 21-42; NT-staging-stuck
(a TaskRefiner mover) asks 6 -> 0; where the mover is JobGenerator's runImpl the brokers', setuppers' and splitter's
logs stay asked -- that thread's own callees (NT-ready-late, MT-ready-late, NT-scouting-stuck's first branch); no
outcome moves.

*Changed (2026-11-21, the harness's rnd16, NT-ready-late):* those brokers were the production ones.  The task is a user
task, brokered by AtlasAnalJobBroker; `_call_tied` asked AtlasProdJobBroker's, AtlasProdTaskBroker's and GenJobBroker's
logs (0 lines, no file), left AtlasAnalJobBroker out (its mark `msg_tag`, `<jediTaskID={} datasetID={}>`, is tied to
no column, so it neither prints the key nor has key marks for the querier), and said "no pass on the row but the one
that moved it" -- on logs the task's brokerage never wrote to, while JobGenerator's lines show 17 failed brokerages.
Now a callee whose class is a plugin of the map's `plugin_choices` (JFC) that no factory config naming it hands out for
the row's vo and label -- FactoryBase.getImpl's fallback: the vo's entries else "any"'s, in them the label's else
"any"'s (`plugins_for`, `plugin_left_out`) -- is left out, and said; the row's vo and label are the rows file's (not
`_row_of`, which reads a value read at as_of as `after`).  A callee left unasked because its mark is tied to no
column is named beside "callees asked: no pass ...", which no longer reads as covering them.  Measured on the 11 of
the 47 reaching `_call_tied` (against c61f136): only those lines move (NT-ready-late and MT-scouting-stuck leave out
AtlasProdJobBroker and two watchdogs, NT-registered-late AtlasAnalTaskRefiner); no outcome moves.  *Not read yet:*
AtlasAnalJobBroker's runs: the querier needs the mark's parts to ask '<jediTaskID=K datasetID=' and '<jediTaskID=K>'
(asked of the map), then a records round.

*Corrected (the harness, 2026-11-21 01:2x):* the 17 failed brokerages are after the move -- rnd16's JobGenerator,
AtlasTaskSetupper and JobSplitter lines (242, 74, 52) all lie after 13:56:41, none in the stay -- and the brokers run
only inside runImpl's passes, which runImpl's own marks show none of in the stay: "no pass on the row but the one that
moved it" stood, on runImpl's marks.  The asks of the brokers' logs added nothing, and could not: `told` already left
out a callee reached through the caller's calls into the mover.  Such a callee is now not asked at all, and said ("...
reached through its calls into runImpl at [193] (666) run inside that function's passes, read by its own marks: not
asked"); the plugin narrowing and the unasked-mark naming apply to the callees left.  Measured on the same 11 (against
4775b09): NT-ready-late asks runImpl's log alone (41 callees -> 1) and names none unasked; NJ-assigned-stuck's main
41 -> 7; no outcome moves.

*Changed (A2s, 2026-11-18, out/gm/qk-design.md "A2s", delegated design):* a stuck value's A2 whose wakers wrote no row
for the key in the window, every waker's log searched whole and the table written here alone (no inbound boundary on
it), ends: no row the mover takes it by came.  It stopped (K55) before.  The map's DFC (tmaeno's fact through the
harness: DEFT writes no command into PRODSYS_COMM) takes PRODSYS_COMM's inbound node away, so MT-paused-stuck's
command rows are PanDA's alone.  A late value with no write in its stay still stops.  The premise names the map's
wakers as every writer of the rows the selection takes.

*Changed (P45's endpoint part, 2026-11-18):* A2's END says an outside request made the row where every way into the
waker enters from a function the map's endpoints say the server runs for a request (updateWorkers' harvester and
pilot ways): `_entry_requests`.

*Changed (P45's writer by the row's values, 2026-11-22, the investigator's u20 NJ-starting-late 2, delegated
design):* where no waker's write prints a row a run would show it by (A2 not read), a late value's waker is named by
the question's row itself (`Rerun._waker_by_row_values`): a column of the row's class one waker writes as a formatted
text -- a branch's `runtime(f'...')` outcome with literal text -- whose format the rows file's value matches, the
holes read off it; exactly one waker matching ends the branch, the waker named as the one that wrote the row the
mover took, with two premises: that its pass writing the column also wrote that row (not read), and that the row's
value is as the rows file fetched it.  NJ-starting-late: the mover's branch (parse_job_output_report) STOP U2 -> END,
the job row's taskBufferErrorDiag holding updateWorkers' 983 'The worker was {status} while the job was
{job_status} : {diag}' with failed, starting and the worker's diag -- the harvester's worker failed while the job was
starting.  When the report row was written (no print) is not read.
P80's first step (the investigator's u20 X re-split, the hop NJ-starting-late waits on; 2026-11-22): with that END,
the rows of the other classes the waker's function writes (the map's KeyFrom writes: updateWorkers' WorkerSpec) are
asked by the question's key, through each read site of the map returning rows of such a class's table keyed by a
column named as the question's identity (`_ask_hop_rows`: getWorkersForJob@1491, Harvester_Rel_Jobs_Workers.PandaID
with Harvester_Workers) -- a statement rows ask of place `hop`, over the stay, which stops no step.  The harness's
panda-server endpoint for those rows (job/get_worker_rows) is not built; until it is, the ask has no rule there.  What
the answer says of the worker's stay (submitTime, startTime, endTime, its status now; no history) is not read yet.

*Changed (P80's reader, 2026-11-22, round rr1; the harness's fieldtest cb67896 laying the worker's rows as a linked
entry, WorkerSpec via JobSpec.PandaID -> Harvester_Rel_Jobs_Workers.PandaID):* where the ask is answered,
`_hop_rows_said` reads it and does not ask again.  For each row it says the time columns in time order, the columns
named `...Status` or `...Code`, and the longest wait inside the stay between two of those times, counting the stay's
ends as times too.  NJ-starting-late's worker was submitted two minutes into the job's starting.  Its pilot ran a day
later, from 15:00:51 to 15:02:09.  Harvester marked the worker failed at 15:10:53 (errorCode 2080, nativeExitCode 80),
eight seconds before the job's move.  The longest wait, 23 h 43 m from submitTime to pilotStartTime, is the batch
queue's.  PanDA keeps no history of a worker's status, so the row is read as last written.  An empty answer, and
tables not read or read in part, are said.  *Not read:* why the batch system held the pilot, which is outside PanDA,
and the diag text.  The column names (Status, Code) are a reading of the answer's own columns, not a map fact.
*Changed (P80's rest, 2026-11-25, the investigator's u30 question 2, NJ-starting-late 4, delegated design):* the
output said the worker's longest wait (submitTime to pilotStartTime, 23:43:19) but not whose it is; the hand reads it
as the site's batch queue, outside PanDA's code, as P104 says what requests reported is the outside's.  Now, where both
ends of that wait are columns of the object, each column's writers by the map -- a KeyFrom naming it (by the class or
one of its tables: updateWorkerPilotStatus' harvester_workers.pilotStartTime), or one saving a whole object into the
class's table (`takes` all or changed: updateWorkers' 874 and 883) -- are each entered by requests alone, up the dump's
reach graph to endpoints' functions (`_request_routes_of`: updateWorkers by harvester_api's update_workers and by
getJobs under pilot_api's acquire_jobs), the line adds "both its ends are written only by requests (...), so the wait
is the outside's" (`_outside_wait`, `hop-wait-outside`).  Not said where an end is the stay's own (its start or the
move), a writer comes up from a function no reach edge goes into that is no endpoint's (worker_synchronization's
daemon, the one writer of pilotStatusSyncTime), a hole of its name may call it (`ReachGraph.holes_spelled`), or a write
statement on the table (the map's transactions) has no KeyFrom telling its columns.  The reach graph has no edge for a
call no reading placed; the hole check stands in for those.

*Changed (P25 (i)'s rest, 2026-11-18, out/gm/qk-design.md, the section on P25 (i)'s rest, delegated design; the investigator's u11
NT-scouting-late u3:4):* where F-4 reads a pass that took the row by the row's time-column value and that pass printed
no key at its selection's print for a row it selects and keeps, the print's condition was false for the row then
(`_unprinted_take`).  The condition is the print's tests less those the key's line ran under, with a flag (a name
bound to True and False only) read as the tests of its True bindings (`_flag_tests`; the map's guard_froms list a
flag's constants by value, 3761's True and not 3764's).  Its names are bound by the map's guard_froms: constants, the
row's status as in the stay, and another column of the row only where no statuslog row lies between the pass and the
rows file's read (K22).  The pass's own values (a rowcount, a container, a parameter) are put the way the print needs
them, as premises.  Where the print would hold for every count of 1 or more of the name counting a value, that count
was 0; else the condition and its open atoms are said.  NT-scouting-late: walltimeUnit was read after the move, so
the count stays open.  F-4 also says a take once where the timeline cache keeps two readings of its column.

*Changed (P25 (i)'s rest, stuck side, 2026-11-18):* a stuck value's mover that judgement 3 found no run of an arm of the
value for is read for a take the row's own time column names (`_stuck_value_takes`): M3(a)-1's timelines of the
columns its statements compare with the clock, over the stay from the statuslog row that began it to the moment the
rows file read the row, then F-4's reading of the take's pass and P25 (i)'s rest on it.  MT-scouting-stuck: sqlEA
wrote assessmentTime at 13:54:18 (getAchievedTasks_JEDI's selection refuses 'scouting'); its pass is asked by its
mark on every machine, 13:44:18 to 14:04:18 (28 asks).  The asks are kept for a records round; they do not stop S1.

*Changed (B, the r10 miss, 2026-11-19):* those 28 asks searched "prepareTasksToBeFinished_JEDI < vo=atlas label=user"
and r10 answered none of them: the function's runs are marked vo=None.  `_row_mark_heads` filled the mark's hole (the
parameter vo, which the callers hand) with the row's JediTaskSpec.vo, the column the map names for it.  A hole is now
filled from the function's marks the records the walk holds show (`_recorded_hole_values`, `RecordedLogs.marks_seen`):
one value there rules over the row's; several leave the head at the hole; none leaves the row's value.  MT-scouting-stuck
asks again with "vo=None label=user" (26 asks: the machines the listing names).

*Changed (F-4 reads a recorded pass first, 2026-11-19, the harness's reading of those 26 asks):* the records already held
the pass at the write (aipanda082's JediDBProxy, 13:54:18,200 - 13:54:19,846, files read whole in r2-r4), and F-4 asked
every machine of the listing and read nothing while an ask was open.  Where the records hold passes at the write, F-4
reads them (and P25 (i)'s rest on them) and asks nothing; the machines whose logs the records lack are said as not
read: another pass there writing the column then is not ruled out.  It asks only where no pass is recorded.
MT-scouting-stuck now reads 082's pass, which printed no key at 3766 (early avalanche's condition false: the count 0).
*Not read:* a pandajedi-only function's asks still go to the server machines' DBProxy log where no pass is recorded
(H-3's rule is read for callers, not for the logs a pass prints to).

*Changed (H-3 read for the asks, 2026-11-19, the harness's T check: NT-scouting-stuck's S1 asked
prepareTasksToBeFinished_JEDI's marks of panda-DBProxy.log on every machine 081-099):* where every route of the mover's
`called_from` passes a hop in `pandajedi/` (or the mover is there), it runs in JEDI's processes alone, and F-4 and L4
ask its marks only on the machines the records name `jedi` (`jedi_routes`, `Rerun._route_machines`); the machines left
out are said (not-asked-off-jedi), and L4's END holds that as a premise.  A route entering in pandaserver, a cut entry
(`… N more`) or none keeps every machine; a listed machine no record names the service of stays.  *Not read:* which of
a proxy mixin's two files a JEDI process writes: the map's model says panda-DBProxy.log under the server and
panda-JediDBProxy.log under a knight, but holds it as no field, so panda-DBProxy.log is still asked on JEDI's machines
(the records hold no `_JEDI` method's line in it there).

*Changed (P25, 2026-11-20, the investigator's u15 NR-T-53639338-mergeWalltime 2, delegated design):* for an
attribute whose writer's run H2 read, H3 first says what called that run and which of the caller's selections handed
it the row (`Rerun._writer_caller_take`).  The writer's callers by the map's calls that own a selection whose
`hand_ons` name a print sure to be made where the row is handed on (`sure_prints`) are asked by the key on the run's
machine over EDGE before it.  A record of such a print under the caller's own mark there is the caller's pass in which
that selection took the row; the last before the run is said with its text.  mergeWalltime: setScoutJobData_JEDI's run
(087, 15:27:31) was called in prepareTasksToBeFinished_JEDI's pass whose sqlEA@3741 handed the task on -- 3768 'got
jediTaskID=N 1/2 finished for reset in running' at 15:27:28,719, the hand's line; the main selection@3696's hand-on
names no sure print, so it is not said to have taken it.  Asks the records do not answer are kept; where the callers
were asked and no such record is there, that is said, and what called the run is left not read (the pass may have
begun before EDGE, or a caller whose selection has no sure print called it): 9 of T138's 18 value cases whose
writer's callers own such a selection, 2 said with the pass (mergeWalltime, workDiskUnit).  *Not read:* the
selection's terms at that pass (the hand's "running, walltimeUnit NULL, finished >= 1"); assessmentTime's form, where
the writer is the selecting function itself and the print is absent.

*Changed (H-3 at an H2 row, 2026-11-20, the harness's T check of 138d46a: NR-J-7425287514-relocationFlag's END went
from storeJobs:372 to one of 2 arms):* H2's reading of an arm that may have written at a row (`_recorded`) first reads
where the row was recorded.  A writer every route of which passes `pandajedi/` (`jedi_routes`) runs in JEDI's processes
alone; a row whose host (the statuslog's `host`) the records name another service's machine (`RecordedLogs.service_of`,
one service named alike in every record) is not its row (`Rerun._jedi_only_off`, not-its-row-a-jedi-writer).
unThrottleUserJobs, called from AtlasAnalWatchDog alone, may not have written at the 'activated' row of aipanda094, a
server, so storeJobs:372 is the one writer left again -- by a reason, where M reached it only because unThrottleUserJobs
stayed unexamined there.  The row's host is the recording process's, as K67's recorder reading already holds it.
And A2's stops (a-waker-s-write-in-the-stay / -window) say "none shown" and name the wakers whose write no row could
show, where "searched whole" read as more than the line before them (MJ-merging-stuck).

*Changed (P91, 2026-11-22, walk w9's W9-a; the investigator's u25a NT-exhausted-stuck 3):* S1's P18 reading kept
prepareTasksToBeFinished_JEDI as a writer by key: its select @3696 takes a task by key in an OR branch (`jediTaskID
IN` simTasks) that L2 never reads, being no statement asking the subject's value.  An own select neither its terms nor
L2 refuse is now read by its routes as L2 reads one (`Rerun._routes`): both callers hand simTasks None, and both routes
restrict the status to six others.  And an own select's restricted pairs are read for the window, as its condition
trees are, where another function's (SWR-2) are read by the row's whole history: the select and its writes are one
call.  *Not read:* @3789's `tabT.status=:taskstatus` is bound through a local (`taskstatus = "scouting"`), which the
map's restricts miss, so its pair on walltimeUnit alone is left, not known over the stay (the rows file holds it at
as_of only): the mover stays until the map reads that bind.

*Changed (P97, 2026-11-22, the investigator's u25a: MR-J-7390438721-destinationDBlock stopped at "a run of <key>"
before H-3 was read):* H-3 is read for every candidate at a statuslog row before its logs are asked, in `_wrote_at`
and in the scan's `_row_at` alike (`Rerun._off_its_host`), not only for the arms `_recorded` reads.  A HammerCloud
job's 'defined' row was recorded on a server; its destinationDBlock is read to JobGenerator's doGenerate,
doGenerateBuild and doGeneratePrePro alone, each JEDI's, so each is said not its row, and with none left H2 stops on
a-reading-that-can-write-the-row: the writer is outside the map's readings (the client's job_api.submit, which the
map's junctions do not hold: the map's AJ).  A scan's row with no candidate left has no arm.  Measured (p9xw and q3y,
filled in later: the commit left this placeholder): MR-J-7390438721-destinationDBlock's stop moved from "a run of <key>"
to a-reading-that-can-write-the-row, with the three readings each said not its row.

*Changed (P95, 2026-11-23, walk w9's W9-c; the investigator's u25a NJ-defined-stuck 9):* a mover with no run of the
key found (killJob, K19 or P1) said nothing of the callers whose judgement kept it from running: copyArchive's
"kill invalid pmerge" calls killJobs at 1251 only where `isValid is False` (1249), and isValidMergeJob prints its
answer at 1991 (`ret=`) in a run whose mark holds the job's key.  S1 and L2 now read, beside such a mover's verdict,
each caller's test on the way to its call reaching the mover whose name the map's GuardFrom reads back through one
callee's print of what it gives (HeldPrinted, the map's AL): the callee's runs of the key over the window, the value
each printed, and the test read with it (`Rerun._callers_judged`, caller-judged).  A run that printed nothing there
took a way the print is not on (the exception's None) and is unread.  Which turn of the caller's loop a run is, is the
map's TurnRun (the map's AV): copyArchive's loop at 1246 calls isValidMergeJob through TaskBuffer, and x20fs ties no
run to it, so the reading says that tie is not read.  Another function entering the callee's way is said: its runs may
be theirs.  Measured (q4d to q4g, the 57 runs on x20g{s,d}): no END or STOP line moved by it; NJ-defined-stuck
reads 9 runs of isValidMergeJob, walk W9-c's count, and NJ-transferring-stuck AdderGen's test off
checkInputFileStatusInJEDI's print (1 run in the window, each print counted once by its own time).

*Changed (P93, 2026-11-23, walk w9's W9-b; the investigator's u25a NJ-defined-stuck 5):* U1 listed datasetManager's
ActivatorThr.run and ActivatorWithRuleThr.run as callers of activateJob and U2 stopped on "none found, and not ruled
out", though each hands activateJobs only the jobs peekJobs fills for the PandaIDs lockJobsForActivator@946 locked,
and that select takes 'assigned' rows alone while the job stayed 'defined'.  U1 now drops a caller whose call hands
the mover, for the parameter its arms take their keys from (the map's KeyFrom), only objects filled from rows picked
by a key from a select's rows (the map's RowKeyTie on the ParameterFrom's way and a container's puts, the map's AM),
where each such select restricts the class's status to values the row's status history before the window's end never
holds (`Rerun._callers_by_selects`, handed-rows-refuse; the history read whole, as P18 reads another function's
select).  The fill (peekJob@511) reads the row by its key with no status term: a row the select took while it held one
of the values would pass whatever it held at the fill, so only a history that never held one refuses.  A caller with a
way the map does not so tie stays (activator.py's run, the file callback, setupper's update_jobs).  Every caller
refused: U1 ends, no caller handing the row.  Measured (q4g vs q4f): NJ-defined-stuck only: ActivatorThr.run and
ActivatorWithRuleThr.run go (946 takes assigned rows; the row's history holds defined, pending), as W9-b; the three
other callers stay at U2 (P92's).  q4d to q4f refused nothing: the tie's column was compared bare with the key columns
spelled Class.attribute (the test stubbed them bare; it now copies the real shape).

*Changed (P14, 2026-11-23, walk W6-c; the investigator's u2 NT-throttled-late 2):* P53's end said every pass of
doForPreStaging printed 180 (`action=throttle_... jediTaskID=<key> for user=...`) and throttled the task again, "why
it took that way is not read here".  The way is decided in the same turn of the loop over (userName, transferType):
176 (`... has too large ... total > limit`) prints under the test at 175 that leads to 180, and 173 the user's total.
Those prints hold the turn's values, not the row's key, so the key's asks never brought them.  The end now reads them
(`Rerun._turn_reasons`, turn-reasons): the turn is the map's (exit_keeps' turn holding the keyed print, loop_targets
naming its values); the turn's value a column holds (userName, JobSpec.prodUserName / workingGroup by the map's AE) is
read from the passes' keyed print and asked of the log over the passes; each turn print with the same turn values is
counted per pass and its numeric holes ranged.  The name's value is not said, only its columns.  Unanswered, the ask
is kept for a records round and the end says the reason is in those prints.  The release itself (195, keyed) is L1's;
which round's total fell under the limit is the next reading (the moving pass's turn), not built.  Measured (q4e vs q4d): NT-throttled-late only: its end says the reason is in the turn prints 173 and
176, asked by the turn's userName (one ask kept for a records round).

*Changed (P14's turn prints read with the turn's values, 2026-11-23, rr4's answers):* with the turn's asks answered,
the end said "173 in none of them" while the records hold 173 for the task's user and type in each of the 96 passes.
173 prints `user={userName} {transferType} total={userTotal} GB`: each hole of a captured line takes the fewest
characters the text after it lets it, so a userName with a blank in it was read as its first word and the rest as the
transferType, and no line matched the turn's values.  `Row.capture` takes the values a reader holds (`known`): those
holes match that value alone, and a line holding another value there is not the row's line with them.
`_turn_reasons` passes the turn's userName and transferType.  Other readers of `capture` hold no value and read as
before; a grep of pin s's logger f-strings finds 176 with two holes and only a blank between them, so a hole whose
value may hold a blank is read whole only where its reader holds the value.  Measured (q6g vs q6f, 0a90cc2's x23s, rr4's records): NT-throttled-late's
end says 173 in 96 of the 96 passes (userTotal 8455..23097) beside 176's; no other run reaches it.

*Changed (P107, 2026-11-23, the harness's r7 for NT-throttled-late; the investigator's u27-ntl step 2):* the turn
prints were read over the 96 passes printing the key, while P106 left the stay's 1208 others unread (kept: the
continues at 189 / 191 keep the turn from every keyed print).  Those passes are cut from the records of
doForPreStaging's mark that U2 read, which end at 18:06-18:10 on 8 of the 9 machines; from there to the release no
record bounds a pass, so the turn's lines cannot be laid on passes.  Where P106 reads the caller's passes kept
(`_kept_stay`), `Rerun._turn_lines` reads the turn's prints over the whole stay line by line, not by pass: asked by
the turn's value alone (the userName), on every machine, of no owner, through the record door's `lines` path
(`RecordedLogs.log(lines=True)`), which reads the asked strings' own lines alone -- no run made whole by its marks, no
end widened.  (With owners None and whole False the door still asked the worker's marks to make the runs whole: 9 asks
in the first debug run.)  Each print is counted over the stay with its first and last line and its numeric holes
ranged, and another print's lines after one's last are said ("after the last 176 (..): 173 in N line(s) from ..").
Unanswered, the ask is kept for a records round and the clause says the lines were asked.  A line is in the stay by its
stamp cut to the second, as U2 bounds its passes: the stay's end is a statuslog time cut to the second, and the
releasing pass's own lines lie in it (the harness on the first form, which compared datetimes and dropped 176 at
03:38:21,491 with the stay ending 03:38:21).  On x41s, with P14's values read off the key's own line (below), the
task's user string is asked over the passes' window and over the stay in one run: 2 asks kept for a records round --
investigator-92's deciding ask for u27-ntl step 2 (the user's totals over 18:10 .. 03:38, which no record held; rr5
answered it, P14's key line below).
*Shows:* "on every machine" rests on the door finding no hole for the asked string over the stay; where each machine's
lines end is not said.  A line in the end second after the change itself is read too; the sub-second order is not
said.  The turns printing 173 without 176 between the first and the last 176 are counted, not placed.  Measured: p107
(P107's first form) vs t41 on x41s, the 42 pin-s runs + j + 3 r: only NT-throttled-late moves; p107d vs ba3 on x39d,
the 11 pin-d runs: 0 lines; p107e (this form) on NT-throttled-late: its STOP gains P14's and P107's asked clauses (2
asks, kept for a records round).  No other run of the 57 reaches `_turn_reasons` (NJ-defined-late's and
NJ-merging-late's P14 lines are the producer's reading).

*Changed (P14's turn values off the key's own line, 2026-11-23, the harness on NT-throttled-late):* the turn's values
(the userName, the transferType) were taken from the first record of each pass that the keyed print's row matched.  A
doForPreStaging pass prints 180 for every task it throttles, so that record could be another task's and its user
another key: P14 read, and P107 asked, another user's lines -- the "173 in 96 of the 96 passes (userTotal
8455..23097)" above is that user's, not the task's.  The values are now taken only from a record whose capture holds
the key, and a turn hole with two values over the key's lines leaves the turn unread.  Where the passes' ask is
unanswered and P106 left the stay kept, P107's ask over the stay is made in the same run, so one round answers both
(two rounds one after the other before).  Measured: p107e vs p107 on NT-throttled-late: the turn's value is the task's
own user, asked over the passes' window (P14) and over the stay (P107) in one run; P14's "173 in 96 of the 96 passes"
and P107's line counts, another user's, are gone.  With rr5's answer to those asks (p107r): P14 "173 in 96 of the 96
passes (userTotal 30735..42251); 176 in 96 of the 96 passes", and P107 "173 in 1037 line(s) from 16:27:35 to 03:38:21
(userTotal 5988..42251); 176 in 1036 line(s) from 16:27:35 to 03:37:40 (maxSize 6000, userTotal 6849..42251); after
the last 176 (03:37:40): 173 in 1 line(s) from 03:38:21 (userTotal 5988)" -- the task's user was over the limit in
every turn of the stay but the releasing pass's, the hand's u27-ntl step 2, and the harness's counts on the same
records.

*Changed (P98, 2026-11-23, walk W11-a; the investigator's u25a MR-J-7390438721-destinationDBlock 1):* where H-3 leaves
no reading of the map that can have written the row (P97), H2 reads the value the row was made with
(`Rerun._came_in`, came-in-from-outside): the makers of the class's rows (KeyFrom.new_row) narrowed to the birth arms
of the first status row (P57's reading), each one's saved object (KeyFrom.object, a parameter) read up its
ParameterFrom ways to an object a constructor made, whose changes on the way (`sources.Way.held`, the map's
HeldSource.changes) hold the store of the attribute -- JobSpec.__setstate__'s spread set `*` at 475 (pin d) by
JobUtils 237 -> JobSpec 1085 --; a literal store other than the row's value ('NULL', the short state's else) did not
put it; the store's value, __setstate__'s `state`, is read up entered at the via's last call and kept to the object's
route: it ends at job_api.submit's `jobs`, an API's parameter no corpus call hands, and across the client's send at
Client.py:200.  A way handed in from pandajedi on a row recorded on another service is not read (H-3: the JEDI pipe's
pickle copy goes through the same 475, W11-a).  Any value way ending elsewhere (a database copy) says nothing.  Said
as H2's stop sentence: the value is the client's; an END from inside H2's window step is not built.  Measured (q4e vs q4d):
MR-J-7390438721-destinationDBlock only: its stop says the value came in from outside the corpus.

*Changed (P98b, 2026-11-25, x65's MR-J-7390438721-destinationDBlock):* the map's BB-3 hands a spread call's
parameter its item, so insertNewJob's `job` from job_api.submit now comes by two ways -- straight (TaskBuffer 455) and
through the bulk insert (TaskBuffer 510 -> 3678) -- to the same object, filled by the same store from the same
outside.  `_came_in` said a value only where one way read, so on x65 the case's stop lost the sentence.  Readings
equal but for their route are one now, said with every route ("handed on by A or by B (which way the run took is
not read)", came-in-from-outside-by-ways); readings that differ otherwise still say nothing.  Measured on x65 (the
map's 10b479f; 40 s cases, 17 d cases and the side sets): only MR-J-7390438721-destinationDBlock moves, its stop
saying P98's sentence again with both ways.

*Changed (E1, the end kinds, 2026-11-30, tmaeno's 2026-11-29 ruling; the investigator's u42 Q6, delegated design):* a
value that came in from outside the corpus (P98) stopped the walk.  Nothing in PanDA moves it; an outside system's
records or map would carry it on.  Now that stop has the code 'outside', and a walk ending on it is an END outside:
the line "END outside: ...", result.json's outcome kind end, code outside.  A fork every stopped branch of which is
one ends so too (its stop takes their one code), and a hop ending so is read on as "END outside".  P97's sentence (no
reading of the map wrote the row) is not one: it may be the map's gap.
Measured: qe-mrj (tree-QX101E = the map's x101 + this and E2) against qq1d (x101 + fc7698b), the one case whose
output holds the P98 reading: MR-J destinationDBlock STOP H2 -> END outside, its words the same after
"END outside:"; no ask.
*Changed (S-3 and P95, 2026-11-23, q4d's NT-pending-stuck):* a callee's print read as the value of a tested name must
print that value, whole or as its text: getTaskParamsWithID_JEDI's 1421 prints `len(retStr)`, and P95 read the length as
the task parameters TaskRefinerThread's tests read.  A HeldPrinted whose way goes through a call the map says computes
of the value (`HeldThrough.gives` computed: `len`) is no longer read, in S-3's `_held_reading` as in P95's
(`_prints_the_value`).  Measured (q4e vs q4d): NT-pending-stuck no longer reads 1421's `len(retStr)` as the task
parameters; no END moved.

*Changed (P82, 2026-11-23, walk W4-b; the investigator's u1 NT-registered-late 4; the map's N, M, O):* H2 said of
reactivatePendingTasks_JEDI only "no pass of the key: 7 run(s) under another method's mark": its mark holds no key, and
in its turn the key is printed only by checkParentTask_JEDI's run (4705, mark `jediTaskID={} parent={}`).  A run of
another method's mark is now read as the candidate's turn for the key where the map's TurnRun (LoopTarget.keyed_runs)
says the candidate's loop calls that method with the turn's value and the key sits in a hole whose parameter the
TurnRun names and whose columns are the row's key columns (`which_ran.turn_of`): said with where the candidate's list
is timed (ReadSiteNode.timed_by: 4663 'start' before the select at 4695) and which of its writes may wait for another
transaction's lock on the row, inside which transaction (MapFragment.transactions: 4729's UPDATE, no NOWAIT,
4694..4749) (`which_ran.turn_notes`).  The key in another hole (`parent=`) is a child's turn.  The turn is said, not
read: the candidate stays unexamined ("no pass of the key" is of its own runs); asking the pass's start by the turn's
mark head and saying the row's turn as T + delta (W4-b) are not built.  Measured (q4g vs q4f): 8 task cases'
unexamined lines gain the turn (reactivatePendingTasks_JEDI, getTasksToExecCommand_JEDI, prepareTasksToBeFinished_JEDI,
releaseThrottledTasks_JEDI); no END moved.

*Changed (P30 / W21, 2026-11-23, walk w10's W10-d; the investigator's u25a MT-ready-stuck; the map's AR):*
ContentsFeeder makes its mark `<jediTaskID={} gshare={}>` anew in each turn of the task loop (173 in the loop at 146 on
pin s, 145 on pin d), so one machine's records of a task glued hours of rounds into one run ("no entry row: the run is
not split", K76's undecided pauses), and 646 was read positive on such a glued run.  Where no loop over the run's
objects is found, turn_parts now cuts at the loop the map's RunStart.per_turn_of names for the run's mark
(`which_ran.per_turn_loop`).  Measured (q4g vs q4f): MT-ready-stuck only: its runs are cut into turns (2 to 8 per
machine), the stay's 5 rounds (09:25 .. 13:25) as W10-d counts, each running no arm; its branches 2 and 4 move from
"one exit every pass took" to S3, a guard false against every arm and none shown (W10-d's taskBroken / taskToFinish
tests are the next reading).

*Changed (P14 on the map's L, 2026-11-23, walk W6-c; the investigator's u2 NT-throttled-late 2):* P53's end now says
the tests on the way to the call each pass made after its keyed print, as the map writes that call's path condition
(ReachCall.conditions, the map's L, f9f9f10; `Rerun._call_conditions`, call-runs-under): doForPreStaging's
throttleTask_JEDI at 182 runs only where `userTotal > maxSize`, the task is not in `thrUserTasks` for its user and
type, the lock was taken and the type is in `userDict`.  Every pass called it, so every pass found the task outside
the throttled list getThrottledUsersTasks_JEDI returned, which no pass prints; why is the next reading (a hand walk
first).  L was asked for P19 and landed on 2026-11-22; until now no querier function read it.  Measured (q4h vs q4g,
NT-throttled-late, the one case reaching P53's end, x20gs): its END gains the clause; nothing else moves.

*Changed (P82's turn at the window, 2026-11-23, the investigator's u26 NT-registered-late):* the turn P82 named was the
callee's run's first record, 19 h before the window: checkParentTask_JEDI's mark is the same in every turn, so a
day's calls for one task glue into one run.  The callee's run is now cut at its entry row (`rows.passes`) and the turn
is the pass nearest the window with a record within EDGE of it -- a turn ends before its write's commit, so it is read
near the window, not spanning it as a candidate's own pass is; a run the entry row does not cut gives its records
within EDGE (`which_ran.turn_part`), and the line says how it was cut.  Measured (q5b vs q5a, the 8 cases with P82's
line, on 874fcf1's x21abc{s,d}): NT-registered-late's turn is now at 03:25:25,272 (22 passes cut); the other 7 say
their cut; no END moved.

*Changed (P82's other callers, 2026-11-23, walk w17's P82):* the turn P82 names is a run of the TurnRun's callee
holding the key, but checkParentTask_JEDI's mark ``jediTaskID={} parent={}`` is printed alike by the other callers of
it the map's calls name -- JediTaskBuffer.checkParentTask_JEDI, called by TaskRefiner's, ContentsFeeder's and
AtlasProdWatchDog's passes; NT-registered-late's 03:25:25,272 fell between TaskRefiner's take and its update on the
same machine.  Such a run is now said as the turn or a pass of those callers, not told apart (`which_ran.turn_others`);
where the loop's function is the callee's only caller, as before.  Measured: (q7c and q7d vs q7a): the 9 runs with a TurnRun line name the callee's other callers
(setDeftStatus_JEDI's, push_task_status_message's 21, update_task_queued_activated_times', checkParentTask_JEDI's
wrapper), three named and the rest counted; no END moved.

*Changed (P82's rest, 2026-11-26, walk W4-b; the investigator's u1 NT-registered-late 4 and u33; delegated design):* the
turn P82 names was said with where the candidate's list is timed (the map's timed_by), but when the turn's pass read
that list was not asked: NT-registered-late's reactivatePendingTasks_JEDI turn at 03:25:25,272 came from a list read
about 03:02 (u33), before the stay began.  Now each turn H2 says (`which_ran.TurnSeen`, `Judgement.turns`, of the
candidates left unexamined) is read further where the read site whose rows the candidate's write draws its key from
(`Rerun._drawn_sites`, the map's KeyFrom as I-4 reads it, now shared with `_selection_false`: 4728's @4695), in the
candidate itself, prints its list's time before its select (`timed_by`, `before`): the list held the row, so it was
read while the select took the row -- of the statuslog's stays before the turn, latest first, the first the select does
not refuse (its own pairs on the status first -- a stay in a status it refuses or is not restricted to needs no column
read, MT-pending-late's 1848 statuslog rows; else `Rerun._route_refuses` at the stay's start, off the rows at hand,
asking and saying nothing, as P132b's fix reads I-4's selections) that lasts longer than `windows.SLACK` (a shorter one
is not told from its neighbours by a log clock) starts the window, the turn ends it.  The candidate's mark heads for the
row (`Rerun._row_mark_heads`) are asked over it, in the turn's log on the turn's machine (`Rerun._turn_lists`,
`turn-list`); in the records, the latest pass of the candidate there starting before the turn is the turn's -- its
passes there running one at a time is a premise -- and its start, the stay it began in and the turn's delta are said; a
start in a stay the select refuses is said so; an ask no record answers is kept.  Turns of one candidate in one log on
one machine in one second are read once, the others named (MT-scouting-late's ,476 and ,477).  Not read: whether the
turn is the candidate's or another caller's pass (P82's other callers), and the 17 ms race with the other pass's write
(u33).  Where the select last took the row long before the turn, the window spans it all (MT-toincexec-late's
releaseThrottledTasks_JEDI, 4.5 days, asked by the mark alone): the latest pass before the turn is what decides, and no
shorter window is known to hold it.  Measured: q82t (tree-QP82T; x65, the map's 10b479f; against ql,
a5e5897's runs) on the 13 cases whose H2 says a turn: 12 gain the turn lines, no END moves, up to three asks more
(HT-scouting-late 27 -> 29; none in NT-staging-late, whose select takes the row in no stay longer than the slack);
NT-registered-late's is asked from 02:42:10 to 03:25:25 on the turn's machine and kept; NT-defined-late does not
move (its turns are setCloudToTasks_JEDI's, whose key comes from no select of its own).  NT-defined-late on
tree-QP133 and tree-QP82T in turn: 29 s, 31 s, 32 s.

*Changed (P137, 2026-11-26, the investigator's u35 NT-registered-late 50 and HT-scouting-late 67-68; delegated design):*
P82's rest read NT-registered-late's turn at 03:25:25,272 as reactivatePendingTasks_JEDI's and asked when its list was
read; the turn lies inside TaskRefiner's run, the one H2 chose the mover by (03:25:25,166 to ,404, the same machine),
and is that run's call of checkParentTask_JEDI (u35: the stay's start turn at 03:06:37, not this one, is the hand's
stage 4).  A turn whose record lies between the chosen run's first record and its last, on its machine, where the mover,
or a function reaching it within two calls, reaches the turn's callee (the TurnRun's, now kept as
`which_ran.TurnSeen.by`) within three by the map's calls (`map_reach.reaching`) -- the candidate's own functions aside
-- is now said as that run's call and not read further (`Rerun._turn_in_chosen`; `turn-in-chosen-run`, the mover itself,
and `turn-in-chosen-run-via`); otherwise as before.  A log line names no process, so a concurrent thread's call of the
callee in the run's span on that machine reads the same (as `which_ran._key_through_call`'s).  Not read: a turn where H2
chose no mover (MT-pending-late, MT-toincexec-late), and a turn of the chosen mover's own loop
(NR-T-53646395-assessmentTime): both keep P82's asks.  Measured: q137b-e (tree-QP137; x65, the map's 10b479f; against
q83a, bba2d13's runs) on P82's 13 cases: no END moves, 10 move -- 8 lose asks (NT-assigning-late 1 -> 0,
NT-exhausted-late 2 -> 1, NT-registered-late 1 -> 0, HT-scouting-late 29 -> 27, MT-scouting-late 2 -> 0,
MT-throttled-late 3 -> 0, MT-aborting-late 2 -> 1, MT-finishing-late 1 -> 0), NT-staging-late's line stands for P82's
slack line, NT-defined-late's is added (P82 said nothing there, no select of its own); q137f-i (tree-QP137B) on the same
13: every such line is the mover's own, the only lines moving against q137b-e.

*Changed (P136, 2026-11-26, the investigator's u35 NT-registered-late 4, walk W4-b and walk A (P116's form); delegated
design):* the hand's stage 4 is the start of NT-registered-late's registered stay: reactivatePendingTasks_JEDI's pass on
the start row's host read its list in the pending stay from 02:42:10, the row was then written registered (03:03:28) and
pending (03:06:37.916), and the pass's write found it pending again at 03:06:37.930 -- a list read before those writes.
No reading said when the pass that moved a row read its list.  Now the pass H2 chose the mover by is read as P82 reads a
candidate's turn (`Rerun._moving_turn`: the chosen run's first record, or the move's row time where that comes after it;
`_turn_lists`, now given the row H2 read): the mover's drawn sites in itself, timed before their select, the window from
the latest stay the select takes that lasts longer than the slack to the turn, its mark heads asked on the turn's
machine; said as the moving pass (`turn-head-moving`, P136), and, where its list's time is read, the statuslog rows
written after it and before the move (`turn-list-since`).  Only where a row was written between the start of that stay
and the move: else a list read in that stay held the row as the move found it, and nothing is read or asked
(MT-scouting-late's prepareTasksToBeFinished_JEDI, its pass its own run); nor where no such stay is or no mark head is
read.  A turn of the mover's own function inside the chosen run is that pass, read once (`Rerun._in_chosen_run`).  The
case the stage needs is a hop case of the stay before (P116's form: the pending stay from 03:06:37.916, moved at .930);
a dry run of it (p136dry) stops at H2 on the start row host's JediDBProxy log for 03:06:37, not in the records: the case
and its rounds are the harness's to make.  Measured: q128b (tree-QP128B = this and P128; x65, the map's 10b479f; against
q83a and q137) on all 72: no line is P136's -- in no case was the row written between the stay the moving pass's select
takes and the move.  Before that condition (q136, stopped), the d set's MT-scouting-late and MT-scouting-stuck read
their moving passes off the records (each its own run, the turn 0 s after its start; three lines for
prepareTasksToBeFinished_JEDI's three selects): the lines it removes.
*Changed (P136b, 2026-11-27, the investigator's u35 NT-registered-late 4, read as P136's hop case on rr13's r6;
delegated design):* P136 read the moving pass only where H2 chose the mover.  On P136's hop case (p136dry's
HT-pending-late-p136: NT-registered-late's rows and records, through rr13's r6) H2 chose none and left one arm --
reactivatePendingTasks_JEDI's, which a late question goes on with (K38) -- and the pass that moved the row was not
read: the case went past H2 and stopped at U2.  Now, for a late question where H2 chose no mover and its possibilities
leave one arm, that arm's verdict is read as a chosen mover's (`Rerun._row_at` -> `_turn_lists` and `_moving_turn`
with *left*): its moving pass alone, the turns H2 said being read already.  On the hop case: the moving pass of
reactivatePendingTasks_JEDI, its turn at 2026-11-15 03:03:17,372 on the start row's host, asks when its pass read its
list (its mark printed at 4663 before its select at 4695) from the start of the pending stay, 02:42:10, to the turn:
one ask more at H2, one string, on that machine.  The run still stops at U2 on pre_action's ask (the key alone, at the
move's second).  Measured (x65, the map's 10b479f): qr136 (tree-QP136D, with P83 (b) as committed and the record
fix below, against q83m, 72 runs, rc 0): no line is P136b's.
*Changed (a records path not made yet, 2026-11-27, the harness's rr13):* a read-on whose hop entry named a records
directory the harness had not made yet failed with FileNotFoundError (NR-J-7424203630-gshare's first run on rr13's
rows, 05:51 UTC: records-h/HR-T-53606611-gshare was made at 05:55).  Now `RecordedLogs` reads a path that does not
exist as holding no records and keeps its name (`missing`), and the read-on's header says "its records ... not
found, read as holding none".  No run of the 72 names such a path.

*Changed (W22, 2026-11-23, the investigator's u26 NR-J-7425287514-VO 1):* where H-3 leaves no reading of the map
that can have written a statuslog row recorded on a server (P97), H2 said "the writer is outside the map's readings"
at every such row -- also at VO's 'defined' (05:00:25) and 'activated' (05:00:31) rows on aipanda094, where the hand
reads the value carried over from insertNewJob:3088 (activateJob's INSERT into jobsActive4 carries every column).
At a row that is not the key's first (the key's row there before it, K29's test), H2 now says no reading writes the
value at that row and the row's change wrote other columns and kept it, the corpus holding the row's writers as a
premise (`Rerun._none_at_row`, held-before-the-row).  The key's first row keeps P98's and P97's readings.  And the
K38 END with one arm left says "the one arm left, the others excluded" -- it said "which the data does not decide",
read as undecided though the arms are (u26's rows addendum, NR-J-7423807701-cloud); the open arm's run is said in
its line.  Measured (q5c vs q5a, 874fcf1's x21abc{s,d}): VO's two rows say so (END unchanged, 3088 by P37);
NR-T-53639338-mergeWalltime's and the answered-rows cloud run's ENDs gain the wording; MR-J-7390438721-destinationDBlock
(P98, the first row) unchanged.

*Changed (P52, 2026-11-23, walk W12-b; the investigator's u25a MT-ready-stuck 5; the map's AY):* S3 reads a name the
map's GuardFrom reads back to several literals by the prints the map places around each place setting it
(`GuardFrom.at_prints`): at the turn the pass is -- the loop each turn of which makes the run's mark anew (P30), else
the call -- a place did not run where a print of its `before` is absent (its row's absence counts) or one of its
`skips` is there.  Where every place of every value but one did not run, and a place of that one is shown to have run
-- every test the map puts it under (`GuardFrom.at_conditions`) is true on the pass's way (its path's guards and the
ways the run printed, `Rerun._settled_on_way`), none read elsewhere -- the name holds that one
(`Rerun._constant_by_turn_prints`, the third way of `_held_printed`).  ContentsFeeder's taskToFinish is False where
717's 702 is not printed, and 150 runs under no test (MT-ready-stuck).  Without the shown place (q8b), a name was read
where no place of its value need have run: TaskCommando's updateTaskStatus was False where 156's way did not run,
though its False place 183 sits under the same `pandaIDs == []`, so arm 197 had a second false guard and rule 21
stopped where the END was (NT-finishing-late, MT-finishing-late, NT-toincexec-late), and the flags of its loop at 4349
hid P75's END (NT-tobroken-late and the finishing pair); JobGenerator's readyToSubmitJob was False where 818's 801 is
not printed, though its False place 630 is under a test read at 580.  Not read: ContentsFeeder's taskBroken, whose
place 640 has its turn-145 `before` (595) printed -- the hand rules it out turn by turn of the inner loop at 241 (each
242 followed by 690), which needs the prints a turn makes once (asked of the map, BE).  Measured (q8b vs q8a, 57 runs
on 4176bbe's x27{s,d}; q8d, the 9 runs q8b changed, with the shown place): MT-ready-stuck's five passes read
taskToFinish (its stop stays); the other eight are q8a's but for P14 (i)'s and P34's.

*Changed (P52-b, 2026-11-23, walk W12-b; the map's BE, f9ad300, `FunctionPrintsNode.loops`):* a place in a loop inside
the pass's turn is ruled out where every turn of that loop printed a print the place's turn does not -- one of its
`skips` there that the loop prints unless a turn leaves early (`unless_early`) -- as many as a print the loop makes
every turn (`every`) and the place's turn printed before it.  A turn that ran the place printed the second and not the
first, and every turn printing the first printed the second, so equal counts leave no turn for the place.  The second
is counted at the most (every record its row finds), the first at the least (records only its row reads and proves),
and the second's absence must count.  ContentsFeeder's taskBroken True at 640 (pin d), in the dataset loop at 241: 242
every turn, 690 unless 641's break; on pin s, 657 in the loop at 251 (252, 707).  A dump before BE reads none.

*Changed (P14 (i), 2026-11-23, walk W12-a; the investigator's u2 NT-throttled-late 2; the map's AX):* the END of a
mover that writes only another value (`_rewrote_observed`) said "it kept the value, or its call refused the row".
Where the callee's write has a precondition bind (`Branch.row_precondition_binds`) whose parameter's ways starting in
a direct callee of the call's line (`map_reach.by_call`) all end at one literal, the term is read with it
(`required_values`), and a row holding a value it does not ask says "its call refused the row" with the term, the
value and where the route hands it (`Rerun._call_refuses`): doForPreStaging's call at 182 reaches throttleTask_JEDI
through JediTaskBuffer's, which hands current_status 'running' at 751, while the task was 'throttled'.  Measured
(q8b vs q8a): NT-throttled-late's END only.

*Changed (P34, 2026-11-23, walk w17; the investigator's u25a NR-J-7425287514-VO 4; the map's Branch.rewrites):* an arm
H2 leaves as "may have written" at a row, whose pass is read as the one whose call recorded the row (K67,
`Possible.recorded`), goes where the map's later writes of its branch name, at that call on the way from the same
point, a store of its column that a write of the call's run takes (`RewriteSite.written`) by an arm H2 shows wrote at
the row on a run of that call's methods there: that run wrote the column again after the arm, in its pass, and the
row took it (`Rerun._rewritten`).  JobGenerator's VO arms (1252, 1993, 2175) come before runImpl:845's storeJobs,
whose insertNewJob run writes VO at 3088.  A stand-in's shown run is its caller's, so it matches no recorder's run
and the arm stays.  Measured (q8b vs q8a): NR-J-7425287514-VO's three arms go at H2, its END is insertNewJob:3088's,
and the ask of the task's row for their guards (P43) is no longer made; nothing else moves.

*Changed (P96, 2026-11-23, walk w17; the investigator's u25a MT-ready-stuck 6):* H's NOT EXISTS term on rows the
rows file links but holds no history of (prepareTasksToBeFinished_JEDI@3694 / @3696 on JediDatasetSpec) said "not
read".  It is read at the passes of the map's prints of the term's columns: a hole naming one column of the class
alone, in a function whose runs' marks hold the class's identity (`_column_prints`: insertFilesForDataset_JEDI's 1146
nFilesToBeUsed, 819 / 1131 nFilesUsed, 1145 / 1212 / 1216 / 1263 status, under `jediTaskID={} datasetID={}`), asked
by the function's marks holding the correlated value over the stay (`_pass_marks`; never by the bare value, which a
stay of hours asks on every machine: F3, rnd14).  Asks no record answers are kept with no stop: the branch reads on as
before.  With records, each pass on a linked row (by its mark's identity) gives the row's columns as printed, read back
through the map's rows (`which_ran.hole_values`: 819 / 1131 build their messages with `str.format`, which the
querier's own shapes read as one hole) -- a printed None says nothing (1263 prints `status=None->None` where the pass
leaves before reading the row), a column two holes of one pass print differently is not read there, and the columns no
print names are the rows file's -- and the
inner tree is read on every linked row at each pass (`hop.row_holds`: SQL's NULL; a value made of columns,
`nFilesFinished + nFilesFailed`, is not read, so only the `nFilesUsed = 0 AND nFilesToBeUsed > 0` way decides).
Stuck and false at every pass: H's stuck stop (K77) naming the rows that met the inner terms, with the premises -- a
hole holds its run's own row's column as the pass read it (the map says neither read nor written, nor which row:
AQ's rest; 1145 / 1216 print `masterStatus`), the rows file's columns unchanged in the stay, nothing read between the
passes (`Rerun._term_by_prints`).  Late, or not false at every pass: said.  The premise is not yet the map's: a hole
naming a column of the class may hold another row's (1145 / 1216 `masterStatus`, the master dataset's status), and a
non-None one would be read as the run's row's; here the term's `masterID IS NULL` keeps a row with a master out
whatever its status, but that is this term's shape, not a rule (the map's BH: which row a hole holds, read or
written).  Measured (p96b vs q8a / q8d, the 5 runs with the line, 4176bbe's x27{s,d}; q9a, before reading through the
map's rows, read MT-ready-stuck's term true by 1145's None): MT-ready-stuck's branch 3 stops at P96 -- false at each
of the 5 passes, the master input row at nFilesToBeUsed=10, nFilesUsed=0, status=ready (walk w17's hand, step 6) --
where its callers' U2 stopped at K55; MT-scouting-late reads 12 passes, not read at the first (late: said); the other
three hold no pass on their linked rows; no ask is added and no END moves.

*Changed (P96 on the map's BH, ad9141c, 2026-11-23):* the premise above is now the map's.  `SkeletonHole.rows` says,
per source, whether a hole's value is the run's own row's or another's, and whether as a statement read it or as an
object holds it (`HoleRow`).  On a dump that reads it, `_column_prints` takes only a hole every source of which is the
run's own row's column as read (`_own_row_as_read`): not 1145 / 1216 `masterStatus` (another row's, `datasetID <-
JediDatasetSpec.masterID`), nor 1212 `datasetSpec.status` (the object's field as held, what the pass then writes).  The
premise says so ("the map's HoleRow: own, read"); a dump before BH is read as before.  Measured (x44, against
tree-QX44): the line names 819 / 1131 / 1146 / 1263 only in NT-running-late, NT-scouting-late, MT-scouting-late and
MT-scouting-stuck; MT-ready-stuck's stop and qo1's NT-ready-stuck's keep their reading (false at every pass, the master
input row at 10 / 0 / ready) with the map's premise; no END moves.

*Changed (P104, 2026-11-23, the investigator's u26a MJ-running-stuck 1):* a stuck value's mover whose every pass left by
an arm writing the subject (updateJobStatus:242, running -> running, the pilot's half-hourly reports) went up to its
callers' passes after the last (I-2) and stopped at K55 on the tail to the window's end (3.4 minutes, shorter than the
reports' interval): update_job, the pilot's endpoint, has no caller the map lists above it.  Where every way into the
mover (its ``called_from``) is a request to an endpoint the map lists (`_requests_of_entries`), I-2 is not taken: S3
reads what that arm wrote and ends where it is the value observed (`_arm_taken`), naming the request route and the last
pass -- what the requests reported is the outside's.  The other movers stay as S1 read them (refused selections,
judgement 3); one left open keeps the run a STOP with its branch.  Measured (p104 / p104b vs qo1 / q8a, 4176bbe's
x27{s,d}): NJ-/MJ-running-stuck and NJ-/MJ-starting-stuck (outside the 57) end at updateJobStatus:240 / 242 (pin s / d),
naming v1/pilot/update_job and the last pass, where they stopped at U2's K55; NJ-/MJ-defined-stuck and NJ-assigned-
stuck, whose passes leave by no arm, are unchanged; none of the 57 moves.

*Changed (P72, 2026-11-20, the harness's T check: NT-scouting-stuck's S1 still asked "vo=atlas"):* B's rule needs the
function's marks in the walk's records, and NT-scouting-stuck's hold none, so the hole fell back to the row's 'atlas'
(every recorded mark of the function, ~114k lines in records-n, says vo=None).  A hole that is the function's
parameter as its calls hand it (`RunKey.parameter`) is now filled from the records alone, else by the literal every way
of the parameter hands (`Rerun._handed_literal`, the map's ParameterFrom), else the head stops at it
("prepareTasksToBeFinished_JEDI < vo=").  A hole that is no parameter is filled from the row as before.  Measured on
the 7 cases reaching the mark heads: outputs unchanged; NT-scouting-stuck's 18 S1 asks now ask the head before vo.

*Changed (2026-11-20, the harness's rnd14 (2)/(b): MT-aborting-late's bare task ID returned 42161 records in 9 min of
DBProxy):* judgement 3's asks of a mover (`_absence`), the column writes' asks of a writer (`_column_writes`) and the
callee asks of a caller's passes (`_call_tied`, by log: only where every callee printing into it has them) go by the
writer's marks holding the key (`key_marks`, `Rerun._by_key_marks`) -- "release_task_on_hold < jediTaskID=N >" --
where it marks its runs by it; a writer with no such mark is still asked by the key alone.  A row of the writer that
prints the key in a hole of its own under no such mark (a logger that writes none) is asked by its own text around that
hole, the key in it (`marks_holding`, for every asker of marks; `rows.hole_literals` reads it off the row's capture):
"update_job(N,", "failed to get taskSpec for jediTaskID=N", "lastJediTaskID=N"; where no such text of three characters
can be read, the writer is asked by the key alone.  Measured: feed_contents_to_tasks's "failed to get taskSpec for
jediTaskID=..." had been lost to the marks, and with it Tr's two passes that chose its arm 158 by positive evidence;
asking such writers by the key alone instead made 13 cases ask pilot_api's logs by a bare PandaID over up to 21 h.  Over
the map (x14ws) 6 functions print so: it, AtlasProdTaskBroker's runImpl, getTasksToBeProcessed_JEDI, pilot_api's
update_job, resubmit_request and JobGenerator.start (a WorkQueue's).  The column writes' asks go so at every call,
by the writer's own subject's class (M3(a)-1's and P3's readings hand no subject), and so do P67's flush prints'.
A writer whose marks hold no key (releaseThrottledTasks_JEDI, getTasksToExecCommand_JEDI,
prepareTasksToBeFinished_JEDI's `< vo=... >`) is still asked by the key alone, and what the records answer is read;
but where they do not, no new ask is made of a shared log -- one `SHARED_LOG` functions or more print into, the DB
proxy's two (482 each; the next log has 47) -- over a window holding a move of the row (`shared_logs`,
`Rerun._bare_over_a_move`): there every call of the key's object and of the rows tied to it prints the key (the
harness's rnd14: MT-aborting-late's task ID from the abort on, 105 MB and more on JediDBProxy).  The reading says so,
the log is not searched there (a hole), and the writer is not ruled out.  Dropping the answered asks too was measured
and left out: 25 of 202 cases lost readings the records held (NT-breaking-late's END among them).
Asking such a writer by its rows' own texts around the key was measured and left out: the rows found lie under marks
holding no key, which the door then asks near the key's records (K60), a selection's whole cycle (NT-ready-stuck: 39
asks of up to 209 strings).

*Changed (P75's first step, the investigator's u4 NT-finishing-late 3, 2026-11-20):* a pass of a mark the method's
calls share is read from the key's records alone (`Log.partial`), so rule 4 took no row missing from it as absent:
getTasksToExecCommand_JEDI's pass at 089 21:41:07,262 (its one key row the orphan pickup's UPDATE, 4611) kept its
command arms (4434-4469), and S2 stopped on "which way pass 1 went".  But a row printing the key in its message
(4350 'start jediTaskID=N command=', 4386 'jediTaskID=N in status:') is in records asked by the key alone wherever it
printed: where the door asked by the key alone, the log carries the key's class's identity columns
(`Log.key_columns`), and `Run.would_print` counts such a row's absence in a cut run too, judged whole by the key's
own searched span (`Row.prints_any`).  NT-finishing-late and MT-finishing-late: S2 reads every pass (70 in the
latter) as running none of the arms that move the status, and the branch stops at S3 instead ("a guard the passes made
false against every arm", none shown).  Records asked by strings (b253b8c's texts, marks) carry no key columns: their
runs hold only the strings' lines.

*Changed (P75's rest, 2026-11-20):* S3 takes an arm no guard was shown false against as kept off by the loop around
it where that loop never came to the key (`Rerun._loop_not_at_key`): of the `for` loops holding the arm, innermost
first, one whose row every turn prints -- a must row of the arm (`which_ran.turn_start`) in the loop's body itself,
nothing before it there that may leave the turn (`rows.may_divert`) -- prints a name its target binds, and no pass
printed that row for the key -- not at all, its absence counted as rule 4 counts it, or only for other values.
getTasksToExecCommand_JEDI's command arms (4434-4469) sit in `for jediTaskID, commandStr, comComment in resList`
(4349) over 4343's rows (PRODSYS_COMM), whose 4350 `start jediTaskID=... command=...` no pass printed for the task.
Where every arm is so kept off, what each pass did with the row is read (`Rerun._handed_on`): the map's hand-ons of
the function's other selections (`ReadSiteNode.hand_ons`), one whose sure print the pass printed for the key (a hole
of the hand-on's key, or the printed bind map: 4611 `sqlOrpU + comment + str(varMap)`); and, the put needing a test
nothing prints, the worker that takes what the call hands on -- L1's mover, where its list is filled by this
function's call (`agents.selection_of`, the call a `call_readings` chain of the selection ends at) -- its first pass
on the key on that machine after the print, before the function's next pass there, asked by the worker's key marks on
that machine.  NT-finishing-late's second branch ends: 089's orphan pickup at 21:41:07,262 and 081's at 21:46:12,559,
TaskCommandoThread's runImpl 7 ms and 6 ms after each; NT-tobroken-late's too (every branch of it now ends), and
MT-finishing-late's, 70 hand-ons, the worker 141 ms to 50 s after each.  As first committed (e31eab6) the row was
only the first one of the arm's must rows in the loop, and NT-defined-late's arms 748 and 767 were read as kept off by
`for ... in task_ds_list` (146): wrong, as 746 and 765 sit deep in the turn, which ContentsFeeder's pass of the task (its
records under the task's mark) left before them; they are read for a guard again, as before e31eab6.  Not read: why the put
ran (its `nRow == 1` test prints nothing; the worker's pass after it stands for it), and a worker whose list is given
another way too (`Selection.others`), or a caller that is not L1's mover (the branch stops on "the worker the call(s)
at ... hand ...'s rows to").

*Changed (LTN's querier side, 2026-11-21, delegated design; the map's TurnKeeps.ends / FallOff / LoopTarget,
codemap 1ea7d95 and a13230f):* S3's loop (`_take_loop`) and P75's "printed by every turn" (`_turn_printed`) are read
off the map's ways of a turn -- each ExitKeeps whose turn of the loop ends it (`ends` "turn": a `continue`; "loop": a
`break`, a `return`, a `raise` no handler inside the loop catches) and each FallOff of the loop's body, with the
prints naming the loop's target on every way to it (`names`).  S3's rows are each way's first such print, its exits
those ending the loop; P75's row must be on every way.  Side by side with S3's own walk over every loop binding an
identity name (82 functions, 112 loops, on x18k{v,s,d}), 7 differ, each read on its pin and the map's right: a print
inside an `if` / `try` on every way is now read (trigger_component_action 175, feed_contents_to_tasks 147,
getTasksToExecCommand_JEDI 4474, getTasksToRefine_JEDI 1377), a `raise` the turn's own `try` catches is no exit
(getTasksToRefine_JEDI's 1274 and 1314, prepare_tasks_to_be_finished_jedi_db's 3771 and 3786), and a logger's mark
bound before the loop names no target (unlockJobOutputReport's 2302: the parameter's panda_id, not the loop's).  On
lkwm's 39 cases and the 5 of the 98 that use S3's loop or P75 (NT-ready-late's END, MT-ready-late, the three NT
P75 cases), no output changed.  A dump whose turns say no ends (before a13230f; an M dump) is read by S3's own walk
and P75's old check (`_take_loop_own`), until the map's train lands.

*Changed (W15, the investigator's u16, 2026-11-20):* the maker's selection's reading (`Rerun._waited_trigger`, P14's
"the last such write for the key in the 10 minutes before the JobSpec was made") took any write its wakers' runs
showed before the birth, and the records hold a waker's asked lines of the whole day: NJ-merging-late named
updateUnmergedDatasets' 'ready' 18 hours before the merge job was made.  Only the writes in the span asked (the birth
less EDGE, or the stay's start) are read now, as A2 reads its stay; none there says none.  The 18 hours between (the
JobGenerator's brokerage failing to place the merge jobs) are P76, not read.

*Changed (P76's first step, the investigator's u16, 2026-11-20):* where no waker wrote for the key in the span asked,
the last such write the records show before it is said, with how long before the birth it was, and why the maker made
the object only then is named as not read (P76): NJ-merging-late's updateUnmergedDatasets 'ready' on aipanda094 at
11-14 09:07:42, 18.3 h before the merge job was made.  "The records show" is the day files asked: an earlier write in
another day is not asked for.

*Changed (P76's rest, 2026-11-20):* the maker's function whose run's mark holds the key (`key_marks`:
JobGeneratorThread.runImpl's `<jediTaskID={} datasetID={}>`) is then asked by its marks from that write to the birth,
and its passes there are grouped by the rows each printed beyond those every pass printed (`Rerun._maker_passes`):
NJ-merging-late, 153 passes from 11-14 09:07:42 to 11-15 03:28:25, each printing 627 ('run brokerage'), 960 ('set
task_status') and 963 ('done'); 152 printed 700 ('brokerage failed'), one 801 ('exec ... jobs') -- the one that made
the merge jobs.  *Not read:* why the brokerage failed (the broker's own logs), and the passes' count is of the passes
cut by their entry rows, not of the agent's cycles.

*Changed (P77, the investigator's u17 NJ-merging-late 3, 2026-11-20):* the waker's write the maker's selection took is
read as H-4 reads a moving run (`Rerun._kick_of`): where the write's pass runs under a mark holding the key of another
object of a class with a history (`updateUnmergedDatasets < PandaID=<a job> >`), that object's last status before the
write is said from the rows file's history, and asked as a `row` where the rows file lacks it; and the waker's callers
within two calls whose runs the map marks by that class's key (`key_marks`: Closer.run's `-<PandaID>`; copyArchive's
main has none) are asked by those marks on the write's machine within EDGE of it.  NT-scouting-late: the write at
17:44:56 on aipanda099 ran under the last scout job's mark, which turned merging there at the same second; Closer's log
is asked (1 ask).  NJ-merging-late: the job of the write's mark is not in the rows file (a row ask), and Closer's log on
aipanda094 is asked (1 ask).  *Not read:* whether that job is the waited row's sibling (its files in the same dataset),
and copyArchive's runs, whose lines hold no job key.

*Changed (speed, 2026-11-20, the map's and tmaeno's reading of the investigator's speed report):* judgement's P
(`printed.prove`, inside which_ran.judge) walked each pass of a mover's runs for each arm, and a running job's
heartbeats print the same lines call after call: NJ-starting-late's updateJobStatus, 72 passes on 9 machines, its
arms 230, 233 and 236 each walked 72 times (~460 s of the case's 596, every answer the same "kept").  P's answer is
now shared between passes whose records say the same -- each record's mark and text with its following lines, in
order, under one mark of one log on one machine, not its time -- for the arm and the judge's other verdicts: P reads
nothing else of a pass.  The 47: outputs identical, NJ-starting-late 588 s -> 176 s.

*Changed (A2's asks, 2026-11-20, found with P20's rest):* A2's reading of the wakers' writes (`Rerun._waker_writes`)
asked their logs naming no runs it reads, so the door asked every mark near the key's records whole: NJ-merging-late's
merge job over DBProxy asked 22 asks of 500 marks of other calls (archiveJob, propagateResultToJEDI, getJobs ...),
none of them a waker's.  It now names the waker's own method (`owners_of`): another call's mark is read from the key's
records alone, as cut, as judgement 3's asks read them.  NJ-merging-late's branch reads to its END from the records at
hand ("process_job_report moved it on 16 s after insertJobOutputReport:2106 wrote a row for it ..."), and
NT-toincexec-late asks one mark (insertTaskParamsPanda's) where it asked eight; the other A2 cases measured say only
the door's notes otherwise.

*Changed (W16, 2026-11-21, the investigator's u18):* that one mark is shared by insertTaskParamsPanda's calls, so its
run glued other tasks' calls, and A2 read their incexec writes (16:16:38, 16:16:43 on aipanda095) as
NT-toincexec-late's: its branch ended "retryTask_JEDI moved it on 2 s after insertTaskParamsPanda:3852 wrote a row for
it ... at 16:16:43".  The records show the task's own write at 16:16:33,895, before the stay.  A pass of a waker's run
holding no record of the key is another call's: only a pass of the key (its `found_by` not empty) writes for it.
NT-toincexec-late's branch now stops on no write for the key in the stay (K55); the TaskCommando worker's order, the
hand's step (P78), is not read.  Measured on the 8 of the 47 reaching A2's writes: only NT-toincexec-late moves.

*Changed (P47, 2026-11-20, the investigator's u1 NT-toabort-late 8, delegated design; the map's MSG, bf49753):* where
the worker an agent's cycles hand their parts to is handed parts another way too (`agents.Selection.others`), a way in
a message processor's file is read in the map's message receivers (`message_ways`, `MapFragment.message_receivers`):
the plugin makes its worker and hands it its list where it starts (jedi_post_processor_msg_processor.py's initialize
at 38) and its `process` fills the list as messages come, so the receivers of that file are its.  The premise then
says what could send them: the sends in PanDA of the type, else the sends whose type is not read and could carry it,
else an inbound boundary; a type with none of the three is said to bring no parts, and the premise is dropped.
PostProcessorThread's: "no send in PanDA names jedi_post_processor; panda_callback_msg_processor.py::
trigger_component_action:179 send(s) a type not read, which could carry it" -- that send's component is the callback
plugin's component_action_map, a configuration the map does not read, so the way stays open (NT-breaking-late,
NT-passed-late, NT-prepared-late, NT-toabort-late, MT-passed-late, MT-toabort-late, MT-tobroken-late; measured on the
map's x17mss and x17mdd: the END's premise alone moves).  A dump before the map's receivers says it as before.

*Changed (the narrow ask, 2026-11-20, the harness's finding on MT-aborting-late's withheld asks, delegated design):*
where the rule above would withhold a mover's asks -- judgement 3's, and L2's reading of an arm's must prints
(`_column_writes`) -- the shared log is asked again by the texts of the prints every run reaching the arm makes before
it with the key in the message (`Branch.must_names`, judgement 3's third premise), each the literal either side of the
key's hole with the key in it (`key_texts`, `Rerun._by_row_texts`, `Rerun._withheld`): "start jediTaskID=N command="
(getTasksToExecCommand_JEDI 4346), "jediTaskID=N status=" (prepareTasksToBeFinished_JEDI 3854, 3907).  Unlike the
texts left out above, they are asked only where the key alone would be withheld, need `rows.MIN_SHAPE` characters
either side or `LONE_SIDE` before (the key's name counted), and are dropped where another function's hole in the map
could print them (its literals either side; "failed to lock jediTaskID=N" is two functions').  The third premise then
counts the prints asked alone (`prints_naming`'s *asked*): an arm whose key-naming must prints are none of them may
have run unseen.  Where the records answer the key alone, it is read as before.  MT-aborting-late (T138's run, the one case of T138's and the investigator's 47 that withholds): judgement 3's two movers above are asked by their texts (2 asks, where none was made); the other seven, withheld in L2's reading of other writers' windows (requestTaskParameterRecalculation:471's, doActionForReassign:364's), get no text and stay withheld -- three of them (setScoutJobDataToTasks_JEDI, reactivatePendingTasks_JEDI, releaseThrottledTasks_JEDI) print no key before their status arms by the dump (reactivatePendingTasks_JEDI's "action=reactivate" is a count print after it); why the others get none is not read yet.  NT-scouting-stuck: the records answer the key alone, nothing changes.  *Not known yet:* what the
door's asks of the marks near the texts' records (K60) cost once a round answers the texts -- the harness counted one
record of "jediTaskID=N status=" and none of the others over MT-aborting-late's window.  P67's flush prints
(`_flushed_writes`) are withheld as before.

*Changed (judgement 4's narrow ask, 2026-11-21, the harness's pv2 finding, delegated design):* judgement 4
(`_late_passes`) went out as the key alone wherever its mover's marks hold none, with no withholding: VT-staging-late-dc2
(pin v) asked the task ID over panda-JediDBProxy.log on every JEDI machine, 20921 records for 26 in the window, 9 of
12 files cut at 1 MB.  It now takes the rule above: its window always holds the row's move (the stay's start to the
move), so over a shared log the records do not answer it is asked by the mover's row texts
(getTasksToExecCommand_JEDI's "start jediTaskID=N command=", every turn's first print at 4207 on pin v), and said with
the premise "a pass printing none of them is not found"; with no text the key alone is withheld, as judgement 3's.
On VT-staging-late-dc2's rounds 1-2 records the ask is the text in place of the ID, nothing else moves; the door
answers it from the bare record of the later rounds with the same 2022 records of the mover's mark S2 read (the bare
ID: 25553).  The 18 of the 47 whose judgement 4 asks by the key alone: outputs and asks unchanged (the records answer
the key alone).

*Changed (2026-11-20, the map's LFS, `MapFragment.log_file_services`):* `files_of` leaves out, for a function every
route into which passes pandajedi, the files the map says no JEDI process writes (`jedi_files`): a proxy mixin's
panda-DBProxy.log (the server's; JEDI binds the logger again for panda-JediDBProxy.log).  This reaches every reader
of a function's logs (H2's makers, L2's marks, F-4, L4, a caller's callees' logs, the mover's arms' asks), not the
machines alone as H-3's ask reading does, and judgement 3's premise that every file was asked (`every_log_asked`): a
file left out is not one missed -- read with the asks alone, the premise failed on it and NT-assigning-late's
updateTaskStatusByContFeeder_JEDI went unasked.  A dump without the table changes nothing.  Measured (59 cases reaching
a JEDI-only function's proxy logs, x14 against x15, which differ by the table alone): no END or STOP moves; 17 asks go
(NT-scouting-stuck 9, MT-aborting-late 7, MT-ready-late 1); NT-pending-late's END names 9 machines asked, not 18.

*Changed (2026-11-20, the investigator's P24 and P65, the delegated design):* L2 says a not-settled selection took the
row at each write the column's timeline reads of an arm its rows key (`_took_by_its_writes`, the map's KeyFrom of kind
rows: lockJobsForActivator@946 at 13:20:49, by 941's prodDBUpdateTime=CURRENT_DATE); not for a statement the map reads
as an aggregate.  H3 reads a guard on a parameter every way of which hands one literal with it (`_guard_by_handed`,
the map's ParameterFrom: prepareTasksToBeFinished_JEDI's 'simTasks is None', every call handing None):
NR-T-53646395-assessmentTime's STOP H3 ends.  Not taken: a file where no row of a function placed there holds the key
read as one the records cannot speak to (the map's reading of rnd15's empty PilotRequests.log) -- by the map's holes
alone it dropped files whose rows print the key under a logger the caller hands in (PostProcessor's doPostProcess) or
in a hole the map ties to no column (datasetManager's main): four of 48 cases lost readings.  It waits on a fact the
map gives of a hole: that it holds no row's key.
*Changed (P24's interval, 2026-11-22, the investigator's u3 MJ-assigned-late 4):* where the selection's condition
needs the column it stamps to be more than a width before the clock -- its own trees, or every call reading the map
gives (`call_readings`: lockJobsForActivator@932's `prodDBUpdateTime<:timeLimit`, settled at datasetManager.py 896
and 996 as naive_utcnow less 3600 s), a branch beside it testing the column `IS NULL` aside -- and every arm writing
the column writes the clock (the timeline's row value in its every-arm-the-clock form), the take says it takes the
row at most once every width, from the write before its first take plus the width, and the row's value as its last
take (`_take_interval`): MJ-assigned-late's "after the write at 09:05:55 (insertNewJob:3053, ppEventServiceJob:5509),
from 10:05:55 on; 13:20:49, the row's value, its last take".  How many takes there were between is not read (the
records show none of 941's writes in the stay).
*Changed (W18, 2026-11-22, the investigator's u22; the map's P84):* a selection L2 reads refused is read as taking the
row too, where its rows key a write that the column's timeline shows in the stay, and the contradiction is said ("the
reading below refuses it, yet a run shows it returned the row in the stay").  The run wins, since a premise of the
refusing reading does not hold.  A selection the map reads as an aggregate is read the same, where a KeyFrom keys a write
by its rows.  The case is prepareTasksToBeFinished_JEDI@3741 (sqlEA, GROUP BY the task).  Its two call readings
restricted JediTaskSpec.prodSourceLabel to ['managed'] (PostProcessor.py:75, jedi_post_processor_msg_processor.py:73).
Yet in NT-running-late, a user task, 3744 wrote assessmentTime keyed by 3741's rows at 14:20:46.709, with 3768 printed
on aipanda091; NT-scouting-late shows the same at 19:53:41.  6b14df1 had made the label decide L2's verdicts (I-4's
birth arm).  The map found the cause: its route reading of a bind drops the unknown value on a route (each route hands
a run-time label) and keeps the else literal 'managed'.  It is fixing that rule; the gate stays as a guard.
With the gate, NT-running-late's getAchievedTasks_JEDI@3303 also read as taking at 14:20:46, from the row's value,
which names every arm writing the clock (3283 and 3744).  The record names 3744.  So a row's value read back in the
same second as a write the records show is now read as that write, and its arms say whose take it was (`_same_second`;
a DATE column holds no fraction).  This also lets the interval say the row's value is the last take there.  Measured as
q84a, then q84b (the 46 cases and NJ-merging-late): only NT-running-late and NT-scouting-late move; 3303 is refused
again; no END, STOP or ask moved.
*Changed (W19, 2026-11-22, the investigator's u23):* a write is the selection's take only where every arm that may have
made it is one of the arms its rows key, for a write the records show and for the row's value alike.  The row's value
names every arm that may have written it; with "one of them is the statement's" it read NJ-pending-late's
stateChangeTime at the move, 09:15:01, as lockJobsForReassign@847 taking the row (841 stamps stateChangeTime), though
__setattr__:402, updateJob:509, updateJobStatus:230 and updateWorkers:951 may have written it, and said the refusing
reading's premise failed.  MJ-starting-late and NJ-starting-late read 841 so at their moves too.

*Changed (a clock term on a time written in the window, 2026-11-23, walk w17's P26; the investigator's u3
MJ-assigned-stuck 1):* L2 read a term comparing a time column with the clock (`col < now + offset`) on the row's time
as if the row held it all the window, and said the selection refused the row.  lockJobsForActivator@946's
`prodDBUpdateTime<:timeLimit` on MJ-assigned-stuck's 13:45:31 -- its own 941 stamps that column on each row it takes,
and 13:45:31 is its last take -- read "true for the row from 14:45:31, after the row's values were read", so S1 said
every call refused a row the selection took five times.  A time after the stay's start (by the move) was written in
the window, and before it the column held a value not read: such a term is no refusal (`_compared`); it is said
false from that time on, before it not read (`_written_in_window`); and D-5's sentence on a column the selection
stamps itself is said whether a route refuses or not (`_routes`).  Where some of a statement's routes refuse and the
map places every call, it says so (it said "the map does not say it places every call").  MJ-assigned-stuck's next
step is not this one: its branch for datasetManager.py::main stops at S2 on K14 before and after.  Measured: (q7c vs q7a, 9700af5's s.a2 / x24d): END the same in all; in 6 stuck runs a
selection refused only by such a term refuses on a call, when, or settles nothing -- lockJobsForActivator's prio-0
route (MJ- and NJ-assigned-stuck), lockJobsForFinisher (NJ-transferring-stuck: refused when, by the high-priority
build), reactivatePendingTasks_JEDI (NT-pending-stuck), rescueUnLockedTasksWithPicked_JEDI (MT-scouting-stuck),
one route of lockJobsForReassign (NJ-defined-stuck) -- with 11 "false from" sentences; the wording moves 12 lines
(NJ-defined-late and NT-pending-late too).

*Changed (P114, 2026-11-24, the investigator's u28):* D-5's sentence ("each pass of it that takes the row stamps it
again") was said where the selection never takes the row again.  It is not said where every call refuses the row
(`_routes`' refused: NJ-defined-stuck's lockJobsForReassign@847, its four copyArchive routes refusing since Q2), nor for
a clock arm every statement of which also writes the asked status to a value other than the stay's (`_moves_out`, by
the map's `KeyFrom.writes` and the status's writers): reactivatePendingTasks_JEDI's 4723 writes modificationTime in
4729 beside 4715's 'exhausted' and 4728's copy of the row's oldStatus, which the row held as running all the stay --
both move it out of pending (NT-pending-stuck).  A copy is read by the row's value of the column it copies, where that
is known all the stay; a value known only at run time keeps the arm.  Measured (x46s / x45d, the 11 runs saying it):
NJ-assigned-stuck (one of its 4), NT-pending-stuck, NJ-defined-stuck and MJ-defined-stuck lose it, one line each; the
other 7 keep it.

*Changed (P94, 2026-11-24, the investigator's u25a NJ-defined-stuck 7):* a term read on a time written in the window
said "before it the column is not read" and left which write put the time there unread (lockJobsForReassign's
`modificationTime<:modificationTime` on 10:03:55).  Now that write is asked as the asked mode asks a value -- "what
wrote JobSpec.modificationTime = 10:03:55" for the row's key (`_what_wrote`) -- walked in the same process by the same
steps on a copy of this run's rows and on its records (`_read_on`, one level deep, no hand), and what it found is said
after the term ("-- what wrote it: ...") and kept in result.json's `asked_writes`.  On NJ-defined-stuck the asked walk
puts out lockJobsForFinisher, lockJobsForReassign, finalizePendingJobs and getJobs by the selection their key comes
from (P42) and archiveJob 1693, updateJob, updateJobStatus 238 and keepJob by their records, and names
getLibForWaitingRunJob_JEDI (Q3) and updateJobStatus 255 / 283 (F3) with their logs asked.  Its asks are this case's
(the same object: no `hop` on their lines).  Once per column and value.
Measured (x48, tree-QP94D against tree-QP79's runs, with the clock pin below): the seven runs reading a time written
in the window -- NJ-defined-stuck names getLibForWaitingRunJob_JEDI (Q3 around 10:03:55) beside the writers its
selection or records put out, and stops on K38 (no pass shown) with one ask left (panda-Watcher.log); NJ-assigned-stuck
and MJ-assigned-stuck stop on K38, MJ-defined-stuck on K37; MT-scouting-stuck ends on rescueUnLockedTasksWithPicked_JEDI
737; NT-pending-stuck ends on one of 2 (updateTask_JEDI 1443 open, lockTask_JEDI 2755 ended); NJ-transferring-stuck
stops on 11 asks.  The cases' own outcomes do not move; their asks grow by 1, 12, 1 (NJ-assigned-, NJ-transferring-,
NJ-defined-stuck).

*Changed (2026-11-20, the investigator's P46 and P56, the delegated design):* H2's window for a value the statuslog's
rows hold beside the status (`windows.value_held`) says the rows after the stretch's first hold it too ("not changed at
them": NR-J-7423807701-cloud, 'WORLD' at pending, defined and activated).  L2 leaves out, as "writes only it", a mover
with no arm writing another value whose every write of the subject the map reads writes the observed value
(`_writes_only`): restartTasksForContentsUpdate_JEDI (1857, 1864, 1917) for a task late in 'defined',
getTasksToBeFinished_JEDI and throttleTask_JEDI likewise; it was "undecided" as if it wrote through its calls (K14).
Measured on the investigator's 48 cases: those four lines move; no END, STOP or ask.

*Changed (P56's rest, 2026-11-20, the investigator's u4 NT-defined-late 3):* L2 also says a not-settled selection took
the row where a run of its function in the stay holds a record of a print in the body of a loop walking the
selection's rows one by one (the map's `RowLoop`, `each_row`) with the question's key in the hole of a name the loop's
target binds (`_took_by_its_loop`): the turn of the row ran there.  restartTasksForContentsUpdate_JEDI@1885's loop
over `resTR` prints 1896 `jediTaskID={jediTaskID} reset {nRow} datasets in ready`: NT-defined-late's L2 says it took
the task at 15:26:40 on aipanda086 (the hand's reading) and at 16:16:57 on aipanda084; NT-running-late's says
setScoutJobDataToTasks_JEDI@3578 took it at 17:20:39 on aipanda086 (3588).  Only the runs of the key the reading has
read already are looked at (`_runs_memo`): an ask here would be one for every statement L2 leaves not settled.
Measured on the 47 against u17's: those two cases move, besides P77's and P17's; no END, STOP or ask from it.

*Changed (P53's rest, 2026-11-20, the investigator's u6 NT-throttled-late 4):* S3 (`_rewrote_observed`) ends where
every pass that ran none of the arms printed a row of its function holding the question's key, in a hole whose name
the call right after it hands on (nothing between that may leave), into a function L2 read as "writes only it": on the
key the pass took the way that writes the value the row holds again, or its call refused the row.  AtlasAnalWatchDog's
doForPreStaging prints 180 `action=throttle_{transferType} jediTaskID={taskID} ...` and calls `throttleTask_JEDI(taskID,
...)` at 182: each of NT-throttled-late's 96 passes did so for the task -- the hand's repeated throttling.  Why it took
that way (the user's transfer over its limit, 176) is not read.  *Premise:* doForPreStaging's mark holds no per-run
token, so a pass cut at its 136 may hold two runs' records (two of the 96 are also read as leaving by 150); the reading
is per record, 180 then 182 in one run.  Measured on the 3 of the 47 with such a mover: NT-throttled-late ends there,
NT-running-late and NT-defined-late do not move.

*Changed (2026-11-20, P70, out/gm/qk-design.md, the P70 walk continued on 2026-11-20 00:32, the delegated design):* a late value's mover that L2
follows (it ran, it did not move the value) is read by S2 from just after the take before the last, where one of its
own selections of the row has a condition every build requires, read on terms comparing columns with the clock
(`_tree_spans`; a term sure nowhere read with the open arms named, as Q1 part 1 says it, and they are the premise),
that held for the row in three spans or more before the move -- the last reaching the move, and failing between them
from the stay's start: each span ends at the write of the pass that took the row (`Rerun._last_take`,
`Passes.begin`).  NT-finishing-late's getTasksToExecCommand_JEDI (`modificationtime < :timeLimit`, 87 spans of seconds)
was read from six hours before the move and stopped on a one-record pass at 15:50:01; it is now read from 21:35:57, and
stops on the last take's pass at 21:41:07, a record under the method's shared mark, read as cut.

*Changed (M3(a)-2, 2026-11-15, out/gm/qk-design.md "M3(a)-2", tmaeno "OK" 2026-11-15):* two readings for a late
question's statement whose turn decides.  (1) Where the turn reads a time column M3(a)-1 starts the stay with but
leaves arms that may write it in the stay, and every such arm writes the clock (`attr_time.NOW`), a run of the row
that printed the column at the stay's start says none wrote it before the print (`Rerun._printed_held`): the print is
a hole of the map's prints reading `.attr` of an object every write of which fills it from the row by its key
(`which_ran.printed_row_column`, K71's reading; Watcher.run's `lastmod:` at 78), its runs asked by the key over the
stay.  The turn's premises say the column held so up to the selection that took the row only where the print is at or
after it; else the arms are named as before, the print said too.  (2) A caller asked by the key alone rules nothing
out, except where the late question's statement it selects with has no cap and its loop over the rows prints a hole
the map says holds the row's key, a statement of the loop's own body before any of the statement's exits
(`Rerun._row_key_print`): from the statement's turn, every pass reaching it prints the key, so with no line holding it
before the move, the moving pass was the first to reach it after the turn (END), and stuck, none to the window's end
stops it (`Rerun._keyed_turn`).  A pass that stopped before the statement (an error before it) is not told from one
that did not run, and is named.  Effect: none on the live 144 yet -- (2) needs the map to name copyArchive main's 354
`Sent Watcher {id}` hole as JobSpec.PandaID (the map's RHC); simulated with that hole named, MJ-sent-late goes to END
by (2) alone, its time column's arms named (on the old version (1) does not hold on peekJob's fill).  For the current
version's cases (v88's NJ-sent), measured after their records round.

*Changed (P16, bundle J, 2026-11-18; the map's HOA and RL, codemap-xliii 6e9a941):* (2)'s print may also stand in the
body of a later loop the map reads as taking every row one by one (`RowLoop.each_row`: getTasksToBeFinished_JEDI's over
`taskStatList`, its rows' copy), with no exit in that loop before it, or be a print the map reads as printing every
element of a list the first loop puts each row into (`ListPrint`: copyArchive main's 885 `str(jobs[iJob:iJob + nJob])`
in the slicing `while`, 864 `str(jobs)`), its hole holding the list naming the key.  The read site is joined by the
statement's owner and line (`Rerun._read_site_of`).  The pass `_moved_across` sets aside as the one that moved the row
on is a moving pass for (2).  NJ-pending-late's main branch ends: the first pass to reach 871 after its turn (08:37:56)
moved the job on at 09:14:58.  Those facts load only with the xliii models.

*Changed (P63, the investigator's u8 W9, 2026-11-18):* the stay's start reads a status arm's tie to its column arm
(`stay_value.tied`; bundle A's A-2, E-2) by the statement's one arm of the column only where one turn on a row can run
both (the map's `flow.together`, the loops around both read as going round once: `Rerun._together_lines`).
reactivatePendingTasks_JEDI's execute writes the status by 4715 or 4728 and modificationtime only by 4723, in 4715's
arm of the `if`: 4728, which began NT-registered-late's stay of 'registered', wrote no modificationtime, and the term
starts at the write's value plus 10 min again (03:16:37.913168).

*Changed (P9, the investigator's u9, 2026-11-18):* U1 reads a caller's call lines one by one as G-5 reads callers: a
line every way through which hands a parameter the mover's moving run printed another literal goes, where one is left
(`Rerun._callers_by_printed`): copyArchive's main calls killJobs from 21 lines, and killJob printed `code=51`; 15 hand
other codes.  And U2, where no pass of a caller holding the key is found in a window searched whole with every log
asked, says its call lines every way to which prints the row's key first (a hole the map names a key column by, a list
of them too) are none of the call (`_calls_printing_key`): copyArchive's 707 'reassignJobs for JEDI at inactive site
... ([PandaIDs])' before its call at 708.  The prints at 739, 779, 810 and 842 list the same PandaIDs, but the map names
no column for their holes (a list appended from a select's rows: stops `element`, `row_item`), so NJ-defined-late's
call is said at [740, 780, 811, 843, 1179], not the rebrokerage's 1179 alone -- the map's part.
*Changed (P130, 2026-11-25, the investigator's u31 HT-pending-late 2, delegated design):* G-5's printed parameters
(`Rerun._printed_parameters`) were read from the function's print rows alone; a mark built once for the run (a tagged
logger's, `create_tagged_logger`) was not, so reactivatePendingTasks_JEDI's 'vo={} label={} limit={} min timeout={}hours
minPrio={}' printing limit=20 and minPrio=None ruled out neither of its callers, and U2 stopped on
doActionForHighPrioPending (K55) beside pre_action.  Now a hole of the run's mark the map names a parameter of the
function by (`RunKey.parameter`) is a printed parameter too, read off the run's token (`mark_values`), where no binding
of the name precedes the mark's line; a name printed with two values is still left out.  G-5 then drops
doActionForHighPrioPending, whose calls hand timeLimit 10 and 30, and P20's ways in read the same values.  A map before
RunKey.parameter adds nothing.  Measured (x65, tree-QP130 against e5c8f99's runs, qf against qe, 72 runs, rc 0):
HT-pending-late alone moves -- U1 drops doActionForHighPrioPending ("its calls hand timeLimit ['10', '30'], none the
value the run printed for it (G-5)"), and U2 reads pre_action alone, stopping at its one log ask; its 26 asks stay.  No
other line moves (G-5 and P20 elsewhere read no mark's parameter).
*Changed (G-5b, 2026-11-30, MJ-starting-late 1.2, the investigator's walk-w41 2):* G-5 read a caller by the ways
whose routes hold one of its call lines.  A caller beyond hop 1 whose hop-1 site hands a literal was never read so:
update_job calls killJob through TaskBuffer's updateJobStatus at 697, which hands user 'job cloning' and code '' as
literals; the ways end at 697, and their routes never hold update_job's 669.  Now a caller's sites between
(`Caller.between`) bring in the ways that hand the value there (the route's outermost call), not those that pass it on
from other callers: TaskBuffer's 1190 is check_file_status_in_jedi's site between and main's too, and main's 1197
hands '51' through it, while adder_gen's 226 hands '60'.  A site between that no way of the parameter goes through
keeps the caller.  The call lines one by one (P9) are read as before.  Measured (x104): g5m (tree-QX104D = the map's
x104 + be1ca4f + this) against x4m (be1ca4f), 69 runs, 5 changed, 3 END-changed: MJ-starting-late, NJ-defined-late and
NJ-pending-late drop update_job by the literals at 697 (pin d) / 683 (pin s), 3 branches -> 2 (in the NJ pair U2 had
excluded it); each is left stopped on killJobs's branch alone (K55) beside main's.  The throttled pair's G-5 lines
name their sites between.  END 57, STOP 12, as before.
*Changed (P29's rest, 2026-11-25, the investigator's u31 HT-pending-late 3, delegated design):* an amount a statement
waits for (`_fill`) was read only from the function's runs over the window judgement 3 asks first; where that ask had
no record, it was "not read", though the run that moved the value on, a run of the same function with its records at
hand, printed it: reactivatePendingTasks_JEDI's limit=20 at 22:58:02.  Now, where no run over the window is read, that
run's mark gives the amount (`_amounts_printed`), said as "the run that moved it, ..., the earlier passes' taken as
its" -- a premise: an earlier pass may have run with another value.  A moving run of another function, or one whose
mark holds another row's values, gives nothing.  Measured (x65, tree-QP29 against P130's runs on the two cases whose
fill was not read, q29b): HT-pending-late's fill line now reads timeLimit = 20; its statement is still "held for the
row at times not known", since the term also needs the row's modificationTime in the stay, which the rows file holds
only after the move and several writers may have written (the L2 asks); NT-defined-late does not move.
*Changed (P132, 2026-11-26, the investigator's u32 HT-pending-late 3 and walk w26, delegated design):* the column a time
term reads was not known as the stay began where only arms writing the status alone may have begun it: M3(a)-1 put
JobGenerator's setOnHold (runImpl:934) under `lacking`, since the status goes on the object there and updateTask_JEDI's
UPDATE, another function, writes it with modificationTime = timeNow.  Now, where an arm writing the value alone may have
begun the stay, the arms left open are read on the start row's host within five seconds of the row, from the records at
hand, asking and saying nothing (`Rerun._start_write`, `_column_writes` with a machine, `say` hushed); a printed bind
map of the column within a second of the row, one value, is the column as the stay began (`Timeline.first`, kept as
`start_written`).  And where a statement asks `col < now + offset` (the offset negative, settled) on every way through
its conditions (`_required_leaves`), with that start known and no write read in the stay, it could hold for the row only
from the start value less the offset (`_earliest_true`, `held-for-the-row-not-before`): the open arms writing the clock
only put that off; those that may write an earlier time are named as premises.  Not read: why an earlier-time arm did
not write in the stay -- walk w26 rules six of HT-pending-late's eight out by the history, the row's values and the
callers' conditions, the two data carousel arms only by records.  Measured (x65, 72 runs, qi = tree-QP132b against qg =
a1296df): HT-pending-late's line gives 22:57:53.964, 8 s before the move, and names the eight earlier-time arms;
MT-pending-late's and NT-registered-late's term is surely false up to updateTask_JEDI's write just before the stay plus
the amount (12:25:29.569044, 03:16:37.913168), where the span ended at the write that one overwrote
(lockTask_JEDI:2751's, getTasksToRefine_JEDI:1372's 23 s before); NT-running-late's `modificationTime > timeLimit` is
said surely false too, from the start value plus 23 h to the move; NT-ready-late's open term no longer says its start
value is unread; the asks do not move.  Before the start read was hushed (qh) it said its window in 39 lines and three
logs it left unsearched; qi says none of them.
*Changed (P132b, 2026-11-26, walk w26 (b), delegated design):* of the arms P132 names as premises -- open arms that may
write the column earlier than the clock -- those read as not writing in the stay are said and taken out: one the map
ties to history arms of its function (`stay_value.tied`) whose every pass records a history row, the history holding
none in the stay (P1's `_history_shows_no_write`, once for each function), or one whose key's selections return no row
of the object, or whose persisting writes take the row in other states, at the stay's start and at each history row in
it (I-4's `_selection_false`, `_persisted_false`) (`Rerun._earlier_unwritten`, `not-before-unwritten`).
HT-pending-late: updateTaskModTimeJEDI 207 and updateTaskStatusByContFeeder_JEDI 1373/1379 by the history,
kickChildTasks_JEDI 5181 by its parent_tid.  Not read: retryTask_JEDI 5367 and updateTask_JEDI 1441, which walk w26
rules out by their callers (the map's caller facts, held), and the data carousel's two, which a file's staging decides
(records only).  Measured (x65, q132g = tree-QP132c against qi = d8d7a4b's tree on HT-pending-late, the one case whose
output holds P132's line): the line names the four arms so read and leaves the other four as premises; nothing else
moves, the END and the asks the same.
*Changed (P132b's fix, 2026-11-26, the investigator's u33 HT-pending-late 3, delegated design):* P132b read an arm as
writing the history column wherever `stay_value.tied` ties a history arm to it, which says the history arm's pass writes
the arm's column -- not the converse: updateTaskModTimeJEDI writes modificationTime at 207 on every call, the status
(205) and the history row (214) only where newStatus is not None.  Now an arm writes a history arm on every pass where
its own block does (`same_pass`: updateTaskStatusByContFeeder_JEDI's 1373 and 1379 with 1370 and 1376), or where its
statement does under conditions of the history arm's own that every way the call comes in by holds
(`Rerun._handed_conditions`: `P is not None` where `sources.none_ways` excludes None on every way, said with where the
ways end -- newStatus handed 'tobroken' at event_picker.py:100 alone).  Measured (x65, q132i = tree-QP132d against qj =
54ffc7a's files on HT-pending-late, the one case reaching it): updateTaskModTimeJEDI 207 is still read as not writing,
now with its caller's fact; nothing else moves, the END and the asks the same.
*Changed (P119, 2026-11-26, the investigator's u29 NJ-defined-stuck 7 and walk w27, delegated design):* H2's Q3 asked a
clock writer on no history row of the object by the row's key alone, around the time it ran; getLibForWaitingRunJob_JEDI
marks its runs by vo and label only, so NJ-defined-stuck's 10:03:55 found none of it.  Now such a writer, its own runs
marked by no key of the row, is asked by the marks of each function reaching it within `CALLER_MARK_DEPTH` (3) calls
(`map_reach.reaching`) whose runs are marked by a column that a column of the row's own rows references in one step
(`referencing`; the row's rows from the rows file's collections, `Rerun._own_collections`: job.Files -> files):
AtlasAnalWatchDog.doForWaitingJobs's `< #ATM #KV doForWaitingJobs jediTaskID={} label=user >`, keyed by
JediFileSpec.jediTaskID, which FileSpec.jediTaskID references.  Each distinct value of that column on the row's rows is
asked over Q3's window, every machine, in the caller's logs (`Rerun._caller_marked`, `caller-marked`); an ask no record
answers is kept, a run found is said by time and machine, the ask says no window line.  Not read: which found run ran
the write (the turn's tie to the write, BJ-5 (b)), and a caller defined twice in its file.  Measured (x65, 72 runs, qk =
tree-QP132e against qj = 54ffc7a's files; the cases it moved again on tree-QP119b, q119h-j): NJ-defined-stuck and
NJ-assigned-stuck say it of getLibForWaitingRunJob_JEDI 2631, asked by doForWaitingJobs's mark for the job's files'
task, one ask each, not in the records; nothing else moves.  qk's form also asked placed arms P94 sends to Q3
(insertNewJob, killJob, updateJob, activateJob) by their callers, though their runs are marked by the key: the arm's own
marks are read for it now.
*Changed (P128, 2026-11-26, walk w25; NT-assigning-late's branch 3; delegated design):* U2 stopped at
TaskCheckerThread.runImpl's passes (K55: none found, and not ruled out), though its call at TaskBroker.py:204 hands
setCloudToTasks_JEDI's taskCloudMap only as doCheck's `{}` (AtlasProdTaskBroker.py:43) and both arms moving the row
(4249, 4275) are under `taskCloudMap != {}`.  At U2's head a caller is now excluded off the map alone
(`Rerun._hands_empty`, `the-caller-hands-an-empty-container`) where every way of one of the mover's parameters whose
route holds the caller's call (`sources.param_ways`) ends at a container made empty, with no change of it on the way and
of one kind (`sources.Way.empty_of`, the map's `made_empty`: a mapping is the builtin `{}` or `dict()`), and each arm
moving the row has in its path a test false on that container (`P != {}` on a mapping; `P`, `bool(P)`, `len(P) > 0`,
`len(P) != 0` on any).  The map's ways covering the caller's calls is a premise, as P132b's `_handed_conditions` holds
it.  Measured: q128b (tree-QP128B = P136 and this; x65, the map's 10b479f; against q83a and q137) on all 72: one case
moves, NT-assigning-late -- branch 3's caller excluded, its K55 stop gone, the case reaching the end on branch 1's END
(runImpl left by 532); no ask more or less; no other line is P128's.

*Changed (P133 (ii), 2026-11-26, the investigator's u33 NJ-defined-late 9 and walk w27, delegated design):* where P14's
producer held its value since before the row was made (P131), the line said only that the producer was not what the row
waited on; NJ-defined-late's job waited on another way into its route's mover, activateJob:
AtlasAnalWatchDog.doForWaitingJobs's turns for the job's lib.tgz input.  Now, after the producer's lines, the route's
mover (its first arm by line) is read as P119 reads a clock writer (`Rerun._caller_marked`, worded
`caller-marked-waited`): each function reaching it within `CALLER_MARK_DEPTH` calls whose runs are marked by a column
the row's own rows reference in one step is asked for each value of it over the question's stay (since to moved), every
machine, in the caller's logs, without P119's premise that the mover's own runs carry no key of the row.
`_caller_marked` returns its lines for its caller to say.  Not read: which turn of the caller moved the row, and P133
(i), the birth value of the row's input rows' status (the lib.tgz status printed as the job is made), to be
designed.  Measured (x65, single runs on tree-QP133 against qk's and q119h-i's): NJ-defined-late with rr8's rows, the
one run of qk's 72 with a P131 line, says it of activateJob 72, asked by doForWaitingJobs's mark for the job's files'
task from 2026-11-14 08:13:58 to 2026-11-15 05:16:36, one ask, not in the records; its END the same.  NJ-defined-stuck
and NJ-assigned-stuck, P119's lines now said by its caller, do not move.

*Changed (P9's rest, the investigator's u1 NJ-defined-late 6 and walk w2, 2026-11-22, delegated design):* a caller U2
asked by the key alone whose call sits in a loop (`LoopTarget`) every turn of which prints a line naming columns of the
row's class (`_turn_printed`) is read by that line (`Rerun._combination_turns`): copyArchive's rebrokerage loop at 1091
prints no PandaID, but 1111 prints the combination's jobDefinitionID, jediTaskID and computingSite.  One ask of its
log, every machine, over the window, by the literal text each print of the loop begins with (`_lead_text`: "rebro:",
"-> skip wait for normal timelimit=", ...).  The turns on the row's combination are the 1111 lines whose holes of
columns the row held all the stay (`_born_only`: jediTaskID, jobDefinitionID) hold the row's values; a column not held
all the stay (computingSite) is not compared, and the count of its values in the lines kept is said.  A turn's other
lines follow its line in its file by offset, up to the next turn's line of any combination, however long they took:
the queries before 1146 may take seconds (the harness), and reading the day files whole costs the same as a narrower
ask; the record is longer.  A turn is read where the next turn's line came, or where one of the loop's ways
(`ExitKeeps` of the turn, `FallOff` of the body) ends after exactly those prints and none prints more on every way --
1111 alone, the last line of its file, may be a turn whose 1133 is in the next.  An aggregate hole is said against
the row's own value (1133's maxModificationTime, MAX of creationTime over the combination).  An END only where every
turn in the window is read, the last went on to the call and no other did (late; none did, stuck), and the first came
within the longest gap between turns after the caller's one selection of aggregate rows began to return the row
(`_turn`).  Its premise, said: one run of the caller at a time on a machine, its lines in the file's order (not read).
NJ-defined-late's branch 3 stops with the first ask until a round answers it.

*Changed (P9's rest, 2026-11-22 12:2x):* a turn's lines end at the next pass's start too: the print on every way from
the function's entry to a turn of the loop (`ExitKeeps.before` of each exit with a turn of it), the nearest before the
loop -- copyArchive's 1090 'total combinations = N' -- asked with the loop's prints.  A pass an exception ended (the
except at 1181 is out of the loop, no way of its turns) left its last turn after 1111 alone; read up to the next pass's
first 1111 line, that turn was "ended (continue@1152, raise@1142)", ways it did not take.  Now it is not read.

*Changed (P9's rest, 2026-11-22 12:5x, the investigator's u23):* an aggregate hole read against the row's own value
says its other sources as the premise: 1133's maxModificationTime is MAX(creationTime) only for a combination 1056
gave; one the activated select gave (1025, kept before 1056's by the overlap removal at 1069-1072) prints
jobs_statuslog's modificationtime, which the map holds as the hole's no_class stop.  "A row of the combination held a
later one" alone would be wrong for such a combination.

*Changed (P9's rest, 2026-11-22 14:0x, on the harness's cr1 records):* the loop's prints are read in a record as every
reader of a row's values reads them (`trace.hole_values` whole, by `_print_values`), not by the capture matched on the
message alone.  copyArchive's logger has no mark, so the reader's split takes a line's first word as the token: 1111's
line is the token `rebro:<i>/<n>:ID=<id>:<the name's first word>` and the rest, a decision line the token `->`; and
the blanks a print begins with go with the split after the level, so the capture's leading blanks are left out.  A
row read so is tried as it is first, then with its guessed holes taking any characters (`trace._loosened`, as
`reads_literally` reads): a name of two words in 1111's `{prodUserName}`.  On cr1's records NJ-defined-late's 172298
lines held none of the combination before; now its 29 turns are read and the branch ends (14 waiting for the normal
time limit, 14 skipped for another job's recent activity, the last going on to 1179).  The test's records are split by
`records.PREFIX` now; they were whole messages, which hid this.

*Changed (P89, the investigator's u24 W20, 2026-11-22):* where the turns are read and said but do not end the branch,
it stops on what of them is not read -- no one aggregate selection of the caller in the map (MJ-starting-late's 8
turns on pin d), the first turn not tied to that selection beginning to return the row, a turn's way out not read, or
the turns going on to the call not the last alone (a stuck value: one going on at all) -- not on K55's "a pass of main
on the row ... none found", which the same output's turns contradicted.
*Changed (P182, 2026-11-30, MJ-starting-late 1.3, the investigator's walk-w42 3):* with no one aggregate selection
of the caller in the map, when it began to return the row was not read, and the turns stopped there.  The caller's
cycles anchor them instead (`Rerun._cycles_turned`): a cycle's mark is the print nearest before the loop on every way
from the entry to a turn (the map's ExitKeep.before) that no test of the map's is over -- copyArchive main's 1015
'timeout value : ...' on pin d, before the try holding the rebrokerage's selection and the loop under `resList != []`;
every run reaching that section prints it, whatever its selection returned.  Its lines are asked over the window on
every machine (an ask of its own: the turns' ask keeps its strings); each must be followed on its machine, before its
next, by a turn on the row's combination.  Where every cycle did, the turns' END says so, with the first cycle's
distance from the window's start; a cycle with no turn (the row not in its selection, or the cycle ended before the
loop: not told apart -- the except's print is not asked) or no line of the mark stops, said.  A stuck stay reading the
turns (P117) asks it too.  Measured (x104): p182b-mjsl (tree-QX104E = the map's x104 + 06f7a63 + this) against
g5c-mjsl (06f7a63): MJ-starting-late's main branch stops on one ask of panda-copyArchive.log over the stay, every
machine (round rr23, asked), in place of the no-one-selection stop.  No other case of x4m / g5m reaches that stop.

*Changed (P117, 2026-11-25, the investigator's u29 walk B on NJ-defined-stuck 10, under P9):* a stuck stay never reached
the reading above: killJob, which copyArchive main's 1172 hands rows to, had no pass on the row, S1 read 1172 as not
settled at the moment read, and the branch ended there with no ask (in a late stay U2 reads the caller,
NJ-defined-late's END).  Such a mover -- reached by a statement S1 reads as not settled, no pass of it found -- now goes
on as a question of its own (`Rerun._stuck_turns`, `Turns`) where its caller's call into it sits in the same loop as
that statement and every turn of the loop prints the row's columns (`_turns_loop`, shared with the reading above): the
caller's turns on the row's combination over the stay, its statuslog row less SLACK to as_of, read by
`_combination_turns` on the stay as a window question (`_window_question`, not at its end: a column born only is read as
the row holds it).  Only the calls in the statement's loop are the call (main's 1179, not its other calls into
killJob).  Measured (x65, tree-QP117 against 64698a1's runs, 68 runs, rc 0): five stuck cases gain the question and its
one ask (panda-copyArchive.log, every machine, the stay, by the leading texts of the loop's eight prints):
NJ-defined-stuck and NJ-assigned-stuck (pin s, the loop at 1091), MJ-defined-stuck, MJ-assigned-stuck and
MJ-activated-stuck (pin d, 1109); the other branches as they were.  MJ-activated-stuck, where no mover had a run of the
key, now stops on that ask, not on S1's "a mover with a run of the key" (its movers' lines stay).  No other case moves.
*Changed (C1 = P179, 2026-11-30, the investigator's u43 Q5, the 12 STOPs with every hand stage ok, delegated
design):* the turns were read for killJob even where S1 had ruled it out by its history (P1: every pass of its arms
records a history row, and the stay holds none).  It did not write the row in the stay, so what its caller's turns
did is not this question's.  Now P117 reads the turns only of a mover P1 does not rule out (`_turns_asked`).
Measured (qgx against qq1, as Q3's): killJob's branch leaves the five cases above.  NJ-defined-stuck,
NJ-assigned-stuck and MJ-defined-stuck each lose an END P9 branch; each case's last line is as before.
MJ-assigned-stuck loses a STOP U2 branch and still stops on its others.  MJ-activated-stuck loses its one branch:
STOP U2 -> STOP S1 "a mover with a run of the key in a log to hand" (pin d's movers with no run found, K19).  No
hand stage of the five rests on the route.  NJ-defined-stuck's names killJob among the arms not holding the row.
MJ-activated-stuck's stage 3, X before and after, ends on the site's side.  The asks are the same.

*Changed (P188, 2026-12-01, the investigator's u55, delegated design):* C1's "no hand stage rests on the route" was
wrong.  NJ-defined-stuck's stage 10 (what ends the stay: copyArchive's rebrokerage kill, its twelve hours from the
row's birth falling inside the stay) rested on the END P9 branch C1 dropped: main's 16 turns on the row's combination,
each printing 1133 and going on to the next.  P1 rules killJob out, which closes the branch but not its reason.  Now
the turns of a mover P1 rules out are read beside it in S1 (`Rerun._turns_beside`: P9's reader in P157's context mode)
-- no branch, no END, no stop; an ask no record answers is kept.  The same skip at L4: its END reads no U1, so G-5's
reading of the moving run's callers (HT-pending-late's stage 2: the pass printing `limit=20 min` was not
doActionForHighPrioPending's at 388, which hands 10 and 30) was no longer said.  L4's END now says it
(`Rerun._moving_run_called`; G-5 hands the callers it drops to it).  Not done: other ENDs that read no U1 (P144's
list read before the stay, O1's turn) still say no caller; the investigator's u55 found no case that lost one there.
Measured: x5o (tree-QX105H = the map's x105 + this) against x5n (x105 + 74a5572; P187 and P187 (b) between reach none
of the 69), 69 runs, 8 changed, 3 END lines changed; END 65, STOP 4 as before; the asks the same in each.  (a): five
stuck cases say killJob's caller's turns beside it -- NJ-defined-stuck 16 turns, NJ-assigned-stuck 17 and
MJ-defined-stuck 3, each printing the skip and going on; MJ-assigned-stuck and MJ-activated-stuck (pin d) find no line
of 1129 holding the row's combination.  (b): HT-pending-late, NT-pending-late and MT-pending-late's L4 END name
pre_action at 43 -- each moving pass printed limit=20 min, minPrio=None.
*Changed (P188 (c), 2026-12-01, the investigator's walk-w48 3):* the line beside the mover named no call, and main
calls killJob elsewhere too (1251, read apart by P95): "why it did not hand it the row" now ends "by its call at
1179" (the calls the turns were read for).
Measured (P159 (d) and P188 (c)): x5p (tree-QX105I = the map's x105 + this) against x5o (x105 + 88a332e), 69 runs,
6 changed, 1 END line changed; END 65, STOP 4 as before.  NT-scouted-late's END adds "; start's cycles on every machine
are not in the records (asked) (P159)", with 1 ask (role context: panda-PostProcessor.log, every machine, the stay
less the slack); its other caller (the message processor's process) has no loop rows around its call, and adds nothing.
The five P188 lines name the call they read (1179, 1197).  The asks are the same elsewhere.

*Changed (P155 (c), 2026-12-01, the map's CN on the investigator's u55 1, NR-J gshare 1):* a container made empty whose
way went through any call was not read by its puts (`sources._elements`); a way through calls that keep its elements --
JobGenerator's `jobSpecList += tmpJobSpecList` at 1876, a copy -- is now, as the map's `heldfrom.elements_read` says
(a map before x107 reads none).  It moved no case: NR-J gshare's H3 asks a run showing insertNewJob:3136 ran and reads
its guard (`job.gshare in ("NULL", None, "")`) in no value way, so the generators' gshare stores the element read
reaches are not read there.  That reader is not built (tmaeno, 12-01: the STOP cases first).

*Changed (P159 (g), 2026-12-01, mine, NT-scouted-late on rr25's r6):* P159 (d) took the take's batch to be the last
selection ending before the take (`agents.batch_of`, an agent's later pass); here the take is the SELECT itself
(getTasksToBeFinished_JEDI locks the rows it returns, before the cycle's 'got N tasks'), so it found 14:33:06's
selection, before the row could be selected, and read nothing.  Now the batch is the selection running across the
take (`agents.batch_holding`: from the line before the SELECT to its count's line).  Part 2's reading follows no colon
("after-a-colon" for P5's and "why is not read" alone).
Measured with the parts below: x7f (tree-QX107F = the map's x107 + this) against x7a (x107 + a27fc26), 70
runs, 6 changed, 4 END lines changed.  NT-scouted-late's END now reads start's 9 cycles for label user on 7 machines
(14:34:08-14:35:04) that did not take the row, each condition of the SELECT true for it then (P159).

*Changed (CN-2, U1's send rule and P158 (b), 2026-12-01, the map's CN-2 on the investigator's u55 2 / Q3,
NJ-pending-late 6; the map's reading of the send):* the map's x107 marks a hole printing several values of its
columns at once
(`RunKey.listed`, `SkeletonHole.listed`: job_api.reassign's `reassign job_ids=[...]`, JobSpec.PandaID).  Its text is
no one row's value: `mark_identities` gives each element, `mark_columns`, the stored-run and P158 caller mark texts,
`hole_ties`, `key_marks` and the other-key reader leave it out (`listed_values`, `key_holds`); `prints_key` keeps it
(a run is found by the key inside the list).  On x107 alone (x7a) U1 took job_api.kill at 557 -- the server end of
copyArchive main's send at Client.py:273, its print now a key print -- for killJob's run's caller, and stopped on
api_job.log: NJ-pending-late END -> STOP, NJ-defined-late, MJ-assigned-stuck (job_api.reassign at 602) and
MJ-starting-late moved alike.  `callers_of` now reads the send: where an entry across a send has a hop on the sender's
side that marks or prints the key, it picks there, and the endpoint's own entry leaves the endpoint out (its run is the
server end of the sender's pass).  P158 (b): whether the request held the row's key is read at the endpoint
(`_endpoint_held_key`): its listed run mark asked by the key around the row's making on every machine and read by
element -- held, none, or not in the records (kept, stopping nothing).
Measured: against x5p (x105 + a27fc26), NJ-defined-late, NJ-pending-late, MJ-starting-late and
MJ-assigned-stuck end on the line they ended on before x107 (x7a's END -> STOP is gone; copyArchive main's branch reads
the move again).  The endpoint stays a caller for a sender whose side neither marks nor prints the key -- on pin s
add_sub main's send at 205 into kill at 557 -- and its log is asked by the key: not in the records, "not needed"
where another branch reads the moving pass (NJ-defined-late, NJ-pending-late, MJ-starting-late); MJ-assigned-stuck's
resetDefinedJob branch was and stays STOP, reassign at 602 asked beside K55's reassignJobs.  That caller does not say
which sender it stands for (not built).  P158 (b) asks in NJ-pending-late and NJ-defined-stuck (reassign's runs whose
mark at 584 lists the key; not in the records).  Asks: NJ-defined-late, MJ-assigned-stuck, MJ-starting-late 0 -> 1,
NJ-pending-late 0 -> 2, NJ-defined-stuck 19 -> 20.

*Changed (P189 (a), 2026-12-01, the investigator's walk-w49, NJ-activated-stuck 2):* S1 kept a mover with no arm of
its own (K14) and no run found "not ruled out" even where every mover with an arm of its own was ruled out.  Every
write of the value is an arm of one of S1's movers, so such a mover is now ruled out with them ("through ruled out"),
where no mover ran and the search reached the whole window; its reach (copyArchive main's has 20 holes) is not read.
P189 (b), add_sub main's arms persisted through archiveJobs, is pin s's gap alone (the map: `tbuf: Any` until PanDA
#878): not built; the activated-stuck case on current PanDA (WJ-activated-stuck, pin 6f33ec80) replaces it.  It moves
no case on x107 (every case with such a mover keeps an armed one open).  No run of x7f says it.

*Changed (P191, 2026-12-01, the investigator's walk-w52, WJ-activated-stuck 1-2):* S1 followed a mover P1 rules out
(no history row of it in the stay) as soon as a run of it was found in the window -- the window starts SLACK before the
stay, so G-3 found resetJob's run at 16:37:09, the reassign that wrote 'defined' before 16:37:19's 'activated' -- and
the fork of one ended with "reached the end", no END line.  Where every run found ended before the stay began, by the
margin its machine's stamps are read within (which_ran's second on the server's machines, the windows' SLACK on
JEDI's, as `which_ran.state_before`), the mover did not run in the stay (`_ended_before`, `Passes.runs`): did-not-run,
its asks dropped as P180's.  A run within the margin, or any run on a JEDI machine within SLACK, is still followed.
x7h (x7f's 70 runs): one changed.  NJ-transferring-stuck's updateJobStatus (2 runs found in the window, the last
ending 08:49:25.742, the stay beginning 08:49:28.871) is out in S1 by it, and the U2 STOP its fork ended in is gone;
the case's end is the same.  WJ (a single on x107j): resetJob is out by it.

*Changed (P192, 2026-12-01, the investigator's walk-w52, WJ-activated-stuck 3-4):* Q4's END (every mover ruled out)
said nothing of why the stay lasted where the value moves on only when a client outside PanDA asks.  Where a mover P1
rules out has every `called_from` entry beginning at an endpoint the map lists (`MapFragment.endpoints`) into which no
corpus call sends (`sources.sends_into`), S1 ends "END outside" (tmaeno's 11-29 rule), naming those movers and the
endpoints' routes (`_outside_only`): on WJ, get_jobs_db at pilot/acquire_jobs and updateJobStatus at pilot/update_job.
Not said: get_jobs_db's terms the request fills (memory, disk, walltime, resource type, the priority order) or the
send after as_of (10:46:17, 62 s later), which the walk lists as context.  On x107j as built, WJ does not reach it:
throttleUserJobs's history pair at 1725 is not taken (infoMap is a dict comprehension's value through .items(); asked
of the map), so Q4 does not hold and S1 stops (two movers open, K19).  On a copy of the dump with that pair taken, WJ
ends "END outside: none of the 32 mover(s) moved it ...; get_jobs_db, updateJobStatus move(s) it on only on a request
from outside PanDA, entered at pilot/acquire_jobs (acquire_jobs), pilot/update_job (update_job) ... (P192)".
x7h (x7f's 70 runs): one changed.  NT-exhausted-stuck's END is now "END outside", naming reactivateTask at
task/reactivate, one of the ways out the hand's stage 3 lists (the kick, and the user's or operators' commands).
Not named: retryTask_JEDI, which a user's retry reaches through TaskCommando's command rows -- TaskCommando is a
daemon, not an endpoint, and who writes the command row is not read here.

*Changed (P192 (b), 2026-12-01, the investigator's walk-w53, WJ-activated-stuck 4):* P192's END named a mover taking
the row by its key beside one selecting it, as if either request could take the row: updateJobStatus at
pilot/update_job beside get_jobs_db at pilot/acquire_jobs, though a request to update_job names a job the pilot has
already been handed.  The movers selecting the row are said first; those taking it by its key (S1's way "key") after,
"only on such a request already holding the row's key" -- where all are such, the first clause says it
(`_outside_said`).  Singles on tree-QX107I: WJ on the copy of x107j, "get_jobs_db move(s) it on only on a request
from outside PanDA, entered at pilot/acquire_jobs (acquire_jobs); updateJobStatus only on such a request already
holding the row's key, entered at pilot/update_job (update_job) ..."; NT-exhausted-stuck, reactivateTask's clause
gains "already holding the row's key".  No other case reaches P192's END on x107.
Not built (walk-w53 2, an END case, for tmaeno's next policy): NT-exhausted-stuck's END says the exit outside PanDA,
not the one inside it closed by a time term -- kickExhaustedTasks_JEDI's `modificationTime<:timeLimit@1950`, true for
the row from 11-24 15:20:22, which the movers' statements reading prints but no record carries to Q4 -- nor the
user's retry: getTasksToExecCommand_JEDI@4339 takes only the rows its wakers write (sendCommandTaskPanda,
insertTaskParamsPanda), whose callers the walk reads as task_api's endpoints (retry, kill, finish, incexec, ...);
naming them is P192 read one step further, through a daemon mover's wakers.
Not changed (walk-w53 1, P191's premise): the walk asks that P191 apply only to a mover whose runs all print the key,
or a run in the stay that prints none is missed.  P191 rules the mover out by its history (K15), as P180 does where
no run is found: a run of it in the stay, printed or not, changed no row there, as its history says.  P191 only stops
following the runs found, all before the stay; a run in the stay printing no key is followed neither with P191 nor
without it.

*Changed (P193, 2026-12-01, the investigator's walk-w51, NJ-holding-late 3):* S3 stopped where every pass of the mover
stopped in a call before the value it set reached the row (P55, adder_gen.py:472) and said why the others were kept
off (the lock), not why the pass stopped.  It is read now by how the process the pass ran in ended, by the map's
DM-1 and DM-2 records: of the kills (`process_kills`) of a process that runs the mover in itself or a descendant
(`_process_tree`: the reach cut at a process start, `module_dispatches`' candidates followed, `process_starts`'
targets each a step -- daemon_loop's worker, add_main's AdderThread.run started at 161), the print nearest the kill
on each way up (`_kill_prints`: _scheduler_cycle's 667 for the timeout kill, 718 for revive; not master_systemd
main's 48, printed once as the master began) is asked on the pass's machine after its last record, to the earlier
of the next take and 10 minutes on, by its longest literal text (`_longest_literal`: the map's pattern holds the
text a `str.format` call hides here), and its first line there is read with its holes' values (`_process_end`).
Each take's run in the lock timeline says it, and where every stopped pass's process is read killed, S3 ends
"END ... the process each pass ran in was killed before its call returned" (P193).  Said as premises: the kill
signals the process's descendants too (kill_proc_tree's psutil children; the map records whom it signals, not that),
and a line's daemon is the module of that name (which module a daemon runs is the deployed config's, not read).  With
it, `rows.Row.texts` reads a line whose first word holds a hole as the logger wrote it (K70's rule widened:
`_hole_heads`, `_first_word`): the parser takes ``worker_pid=NNN`` of utils.py:667 for the token.
The master's prints go to its stdout, which the map places in no file on x108; x109 (the map's LF: the service
templates' redirects, `stream_redirects`) gives the master's 27 stream statements panda_daemon_stdout.log.  On a copy
of dm2s with those files set and records answering the part's asks from rr27's lines (r10), NJ-holding-late ends:
093's pass killed at 15:35:49,497 and 098's at 15:46:44,222, each "killing worker since daemon add_main took 721 sec ,
exceeding its timeout 720 sec".  On x109 it asks the same 4 (667's and 718's literals on each pass's machine after
its last record) and stays STOP until a records round holds them.  Not read: the run's own start and end in
daemons.log (r9), the walk's elimination, which the kill's line makes a check.
Measured (x8i -> x8j: tree-x108 with the querier at cbb71f6, then with P193; 26 sets, 72 runs): none changed -- on
x108 the part asks nothing, and the first word read with its hole (`_hole_heads`) moves no other case's line.

*Changed (CI, 2026-12-01, the map's CI-like run of T 5359b73):* `evaluate.pure` imported every helper's module at its
first call, whatever name was asked, so a call no helper answers (`EventServiceUtils.isJumboJob`) imported
panda-server.  The tests' corpus holds no panda-server modules and CI installs none: test_p52 and test_p83b failed
there, and only the project venv's installed panda-server let them through (seven tests dodged it by filling `PURE`).
`_PURE_AT` names each helper's corpus module and attribute; `pure` imports only an asked helper's module and returns
None for any other name, importing nothing.  A real run reads the same functions for the helpers' names and None for
the rest, as before.

*Changed (P159 (d) and P17, 2026-12-01, the investigator's walk-w56, its audit of u64):* P159 (d)'s cycles beside
P8's END took part 2's reading alone (`_passed_left`'s first item) and dropped its premises and what no log prints of
the selections it leaves, which (C) says: NT-scouted-late's END said the 9 selections' terms true for the row and
stopped, where NT-breaking-late's and NT-passed-late's say "not known: what left the row out ... -- no log prints
which".  It says both now (`cycles-beside-premises`, `which-left-it-out`).  And P17's unprinted-lock reading
(`kept-off-by-an-unprinted-lock`) began with no "; " where (C) joins its kept readings with nothing between:
NT-passed-late's "some at oncethe 75 selection(s)".  Measured (x9k -> x9l, T 11c29b4's tree and this; 68 runs in
both): those two changed, nothing else.

*Changed (P194, 2026-12-01, the investigator's u41 question 9 (1), walk-w35, walk-w55 (b), walk-w56; tmaeno's OK):* a
loop cut or a guard an outside service's answer decides was said by its condition alone: NJ-assigned-stuck 2's
ActivatorWithRuleThr loop "printed 963 and not 968" (D-4) and S2's P26 cut, MJ-assigned-late 2's, NJ-transferring-
stuck 1's `nTokens <= nOkTokens` false.  `_outside_answers` follows the map's GuardFrom from the tests a cut is
printed under (or a settled guard) -- a constant set under another test, an object's field changed under another --
to a name holding a call's value whose route begins at an asking outbound boundary's call site (965 <- 962 under
961 <- 958 under 952 <- repInfo, DDM / Rucio's answer to `RucioAPI.list_dataset_replicas` called at 943; 708's
nOkTokens from `list_file_replicas` at 697); `_answer_printed` says whether a line of the function prints it (707
does), and `_answer_beside` the test's other names with what the map says they come from (952 reads repInfo against
rse_endpoint, from SiteMapper: the site's input endpoints, configuration; walk-w57 3.1).  Where no print names the
answer, that alone is said, not that no log prints it: 968 prints `str(replicaMap)`, which holds the answer repInfo
is taken from, when a later job of the run gets there (walk-w57 3.2).  `_outside_cut` then reads PanDA's
record of the other side before saying it: the inbound message receivers the map marks as crossing a boundary
(Rucio's transfer-done and datasetlock_ok, to process_file_callback / process_dataset_callback), asked over the cut's
window in their handlers' logs by the names of the row's input files waited on (not 'ready' as read, else -- a late
value's rows -- each; the rows' lfn and dispatchDBlock, which those handlers print).  None came: END outside, at S2's
cut (`cut-decided-outside`) and at D-4's END (`handed-none-decided-outside`), with the premise that a file turns
ready by such a message or that answer (no other writer of the file's status is read: the map's KeyFroms give their
lines, not their values).  One came: said with its time, the cut's stop or D-4's END as before.  Asked: kept, as
before.  A settled guard so decided is said beside its reading (`guards-decided-outside`), not ended.
Open (walk-w57 3.2): a failed call reads as no answer (944-945 make it `{}`) and prints nothing, which the line does
not say; and a later job's 968 line holding the block's replicas, under its own PandaID, is not asked -- by the
dispatch block's name in panda-datasetManager.log over the cut's runs it would be a record, not an absence.
Measured (x9l -> x9m, tree-QX109M: P194 before walk-w57's amendment; 67 runs): NJ-assigned-stuck, MJ-assigned-late
and NJ-transferring-stuck changed (the P194 lines; asks 1 -> 3, 0 -> 1), no END changed, nothing else; all END.
The amendment changes only those lines' wording (singles x9n-s1 / x9n-s1d on tree-QX109M3).

*Changed (P194's absence, 2026-12-02, the harness's check before rr31 and rr31's records):* a name missing from the
inbound messages' log ended the cut outside, though process_dataset_callback's 96 and process_file_callback's 123
print only at DEBUG and the second only for the activities its configuration lists -- rr31 gave NJ-assigned-stuck
0 lines (that log had given 0 lines in 5 earlier asks), and MJ-assigned-late its block's datasetlock_ok but no lfn
line.  `_handlers_printed` now reads the absence by the handlers' own lines of any name in the same log and span:
each handler's one print with the most literal text (`_literal_weight`: 96's `site=`, 123's `start for lfn=`; not
`start` or `done`, which every callback prints), asked by its longest literal, a record kept where the handler's row
matches it.  They printed: END outside as before, saying how many lines and whose, with the premise that a message
its handler leaves before printing is not read.  None: `inbound-messages-unread`, the stage as before P194.  Not
recorded: `inbound-messages-live-asked`, kept.  And a came line counts only lines inside the span (rr31's 'done' 2 s
after MJ-assigned-late's end was counted) and says how long before the span's end the first came (MJ-assigned-late:
13:33:45,434, 0.6 s before; its stay ended then).  Not measured as a whole: the change reaches only P194's three
cases (x9m: nothing else moved); singles x9o-s2 / x9o-s2d on tree-QX109M5, all END as before.

*Changed (P195, 2026-12-02, the investigator's walk-w54; in scope by tmaeno's word of 2026-12-02):*
P193 read the kill of a stopped pass's process as the first such kill line on the pass's machine after its last
record, binding kill and pass by time order alone.  `_run_bound` binds them by the run the kill ended: the map's
`run_ends` of the dispatch on the kill's chain (daemon_loop's `the_module.main` at 261 / 273: returned 269 'finish
looping', 274 'finish'; raised 278 'failed to run daemon') asked on the pass's machine from its first record to the
kill (`_kill_print`, now with the ask's reason), a line counting where one of its values names the module.  None:
the pass ran in the run the kill ended (`process-run-bound`), premise: one run of a daemon at a time under its
master.  One: not bound (`process-run-not-bound`).  Not recorded: asked (`process-run-asked`).  No run_ends: not
read.  Not used: the kill line's `now_ts - worker.dem_ts` as the run's start (the map's dem_ts source stops at the
worker's pipe, 638) and the run's start line (no map part gives a run's start prints).  NJ-holding-late asks 6 lines
of panda-daemons.log (r9 asked 'add_main finish looping' and the like, which cannot answer 'finish looping').

*Changed (P196, 2026-12-02, the investigator's walk-w53; in scope by tmaeno's word of 2026-12-02):*
NT-exhausted-stuck's END said "END outside: ... reactivateTask moves it on only on a request from outside PanDA",
omitting the exit inside PanDA that waits on time and the command exits.  (a) A mover S1 refuses by a clock term that
turns true after the window (`Missed.turns_after`, filled by `_compared`) is said after Q4's reading, grouped by
statement and time (`ruled-and-waits`): kickExhaustedTasks_JEDI and record_task_status_change, by 1968, from 11-24
15:20:22.  (b) `_command_exits`: the command rows S1's movers take (`agents.waker_readers`' insert wakers), by value
and by each route's outermost function -- an endpoint whose client no PanDA code calls (`_client_callers`: Client's
finish_task and kill_task) or a message's handler: outside; a PanDA caller reaching a selection the waker is keyed
by that does not select the row's value: refused (TypicalWatchDogBase's finish by getAchievedTasks_JEDI at running /
pending, AtlasProdWatchDog's pause by getTasksWithCriteria_JEDI at running); else open (getTasksToBeProcessed_JEDI's
finish at 3360, the workflow's cancel_target kill, TaskRefiner's resume, and retry / reload_input through the client
RecoverLostFilesCore.main calls).  (c) An open route keeps the END from "outside": NT-exhausted-stuck's END is a
plain END now.  Open: whether each command acts on a row at the value (getTasksToExecCommand_JEDI's per-command tests
over taskStatus, through JediTaskSpec's status lists) is not read; nor where the open routes' keys come from.
P192's own outside reading (`_outside_only`) is unchanged.

*Changed (P194's outside, 2026-12-02, rr32's records and the harness's reading of them):* rr32 answered
NJ-assigned-stuck's handlers' lines: process_dataset_callback's 96 printed on every machine all the span,
process_file_callback's 123 none.  Two faults showed.  (a) An END outside was closed by the mover's history: P161's
`Rerun.caller` closed every stop of a caller branch so (ActivatorWithRuleThr's branch, its turn's cut read as the
outside's, ended "not read on the row, but ... wrote no row in the stay"), and P166's fork closed the mover's branch
that stop stood in.  A stop coded `OUTSIDE` now goes up as the branch's END outside in both, as where no history is
read (P161 and P166 (b) keep a branch its records read), and a fork's branch line says "END outside:" for one, not
"STOP".  (b) The outside was read from one handler's lines while the other printed none.  123 is gated by the
processor's configuration before its print (62: no activity listed, the handler is not called; 117-118: the
message's activity not listed, it returns), so its silence fits that as well as no message coming; the
configuration is not in the data.  A handler that printed none beside one that did: `inbound-messages-quiet-unread`,
the absence of the names it prints not read, and the stage goes on as before P194 (NJ-assigned-stuck: the D-4 END).
(c) `_handlers_printed` counted the handlers' lines over the whole record, which runs past the span (its day
files): one count for NJ-assigned-stuck's 6 h and 13 h spans.  Its lines are cut to the span, as the came lines are.

*Changed (P196's names, 2026-12-02, x9q's WJ-activated-stuck):* P196's clause on the movers waiting on time named
them, and the statement refusing them, by the function alone ("main can take it, by main@499"), which does not say
whose main it is (copyArchive's, beside add_sub's and datasetManager's in the same output).  `_waits_said` groups
them by statement and turn, each named with its file as the command exits' callers are (copyArchive.py::main).

*Changed (P199 (a), 2026-12-02, tmaeno's OK; the investigator's walk-w58 1):* P196's command exits left every route
"not read", though the reader of the command rows refuses some commands by the task's status.  `_reader_refusal`
reads getTasksToExecCommand_JEDI's own tests with the map's GuardFroms: the names read from the command's column
(prodsys_comm.comm_cmd) bound to the route's value and those read from the row's own column to the row's value (the
map's evaluator, as P25); every arm writing the row unreached or blocked, a name its path tests (isOK) set False at
a line whose conditions reading the command or the row hold -- the command is refused there, its routes not open.
Conditions reading neither (the task's row found, 4383) are taken as passed, said.  NT-exhausted-stuck: resume
(4406), avalanche (4411) and release (4416) refused at exhausted; TaskRefiner's resume route no longer open.  A test
over a list a method gives (statusToRetry()) is not read, so retry, incexec, kill and finish stay as P196 read them.
Open (P199's rest, a map ask): a route's guard read on the row (HPO's is_hpo_workflow), its key's source (a workflow
step's target), file channels (recov.*), and kickExhaustedTasks_JEDI's DF clause on the waiting mover.

*Changed (P199 (b1), (c), 2026-12-02, tmaeno's OK; the investigator's walk-w58):* two readings of P199's rest need no
map part: the map already asks its Runnables at the guards (task_complex_module.py:2293 is_hpo_workflow,
task_standalone_module.py:1978 disableAutoFinish), and P43's `_guard_by_spec_row` runs them on the row.
`_route_shut` reads each step of a command's route (a call on the way into the insert) by its path conditions: one a
spec method reads false on the row shuts the route (`command-shut`), not open -- NT-exhausted-stuck's finish from
_check_task_with_unprocessed_inputs (2313, 2376), under 2293, the task's splitRule holding no HO.
`_arms_by_spec_row` reads a mover waiting on its clock term the same way, by its arms on the subject (the map's
junction branches): the waits clause says the arm shut and what the arm left writes -- kickExhaustedTasks_JEDI's
exhausted arm (1980, under 1978's disableAutoFinish()) shut where the splitRule holds no DF, so it writes finishing;
where every arm left writes the observed value, it says the mover does not move the row.  The object the method runs
on is taken as the row's, as P43 takes it.  NT-exhausted-stuck's END stays plain: retry and incexec (through
RecoverLostFilesCore's client calls) and kill (cancel_target, a workflow step's target) stay open.  Open (asked of the
map, to-map-p199-p197-asks): an insert's keyed_by through an object's field (the step's target_id), and file channels
(recov.* written by the HTTP handlers, read by recover_lost_files_daemon's glob).

*Changed (P194's follow-up, 2026-12-02, in scope by tmaeno's OK; the investigator's walk-w57, its after-section):* an
outside answer was said by whose answer it is and the test reading it, not by what the call asked, though the
asked arguments are the answer's other input (FinisherThr's list_file_replicas at datasetManager.py:697 asks with
rses ['dummy'] by default: no token is found then, whatever the outside holds).  `_answer_asked` names, after the
call, each parameter of the boundary's function the map's ParameterFrom reads, by the ways its value comes whole at
that call (a source with no paths; a part of another left out): the source's name and steps, where it ends (a line
of another file with its file's name), a container made empty with where it is put into, a value the map does not
read said so, and a caller's print of it.  Which way the run took is not read (said).  P194's other follow-up --
952's rse_endpoint named from DEFAULT_SITE -- is dropped: tmaeno's panda-server change removes DEFAULT_SITE.

*Changed (P198, 2026-12-02, tmaeno's OK; the investigator's walk-w57 2):* P8's END said the step the stay began in
went on long after it (NT-scouted-late: prepareTasksToBeFinished_JEDI's pass, 64 s) without where the time went.
`_step_gap` reads the step's pass's own lines from the stay's start: the widest gap between two in a row (60.9 s
between 3909's line for the pass's 5th task and 3934's 'skip ... due to deadlock'), their rows, the calls the
function makes between those rows (the map's reach record, its owner spelled with the class: setScoutJobData_JEDI
at 3931), and the key the first line prints (a hole naming an identity attribute of the row's class).  Those calls'
and what they reach within 3 calls, their lines under that key over the gap on the pass's machine, are asked; read,
each one's first and last line and the last before the gap's end are said; none, said so.  Premises said: the lines
are one pass's; a gap in its prints is not proof it did nothing else.  A reached def its file holds twice names no
file of its own (its lines are read where another's file is asked).  Open: the records round for NT-scouted-late
(asked of the harness).

*Changed (P196 (b)'s inserts of a literal, 2026-12-02, in scope by tmaeno's word that an END made correct is the
current work; the investigator's walk-w58):* `_command_exits` skipped an insert waker with no routes -- the map gives
routes only for an insert whose column takes a parameter -- so insertTaskParamsPanda's incexec at 3852 (a
resubmission of the same task name, an exit by request in walk-w58's hand END) was not said at all.  Such an insert
is now said "its callers not given by the map: not read" (`command-unrouted`) and counted open, so no END turns
outside on it.  Open (asked of the map, to-map-literal-insert-routes, its part RL): the routes into a literal
insert's function, read then as any other route.

*Changed (the investigator's check of the outputs, walk-w58's after-section, 2026-12-02):* three readings above were
wrong or short.  (1) With inserts of a literal said, comm_owner=DEFT -- which both inserts write on every command row
-- came in as a command, and `_reader_refusal` refused it at exhausted by 4406: no GuardFrom of the reader binds
comm_owner, so every commandStr test was taken as passed.  Now a column no name of the reader holds refuses nothing,
a blocking line must read the command's name, and a column every insert writes with one value (another column
telling the commands apart) is said on every command row, no exit (`command-on-every-row`).  (2) An endpoint whose
client PanDA code also calls (task/retry, task/reload_input through RecoverLostFilesCore) was said only as PanDA's
route: it is said outside at the endpoint too, the client's caller beside it (still open).  (3) P198's edge lines
are said with their level and message (3934's WARNING 'skip ... due to deadlock' is in the records already).  Not
read yet (new readings, to design): the writer-side gate on a command (_check_command_allowed: retry at exhausted
needs a production role); NJ-assigned-stuck's dispatch blocks read by their dataset names (datasetlock_ok).

*Changed (P200, and P198's second half on rr33's records, 2026-12-02, tmaeno's OK; the investigator's walk-w58 and
its after-section):* (1) a command's writer-side gate was not read: sendCommandTaskPanda refuses retry at exhausted
unless the request has a production role (_check_command_allowed 3974-3977, called at 4047, tested at 4048).
`_writer_gate` runs the call a Runnable is asked at in the insert's function, whose targets the insert's path
conditions read, with the command parameter (the insert's SetFrom) bound to the value, a name of the row's own column
(its GuardFrom) to the row's value, a bool parameter both ways and any other None: refused every way -- said, its
routes listed and none open; only some ways -- "only where prodRole is True" beside its routes.  NT-exhausted-stuck:
retry taken only with a production role; resume, avalanche and release refused by the writer as by the reader.
(2) P198's second half, on records-r7: the key's own lines over the gap are read alone (the door's P107; asking the
owners' marks beside them pulled other runs in), each placed by its mark's function (the reach record's class
dropped, so of_mover's name matches); another caller's lines on the same key (setScoutJobDataToTasks_JEDI) are said
apart, the lines carrying no process id; the last line before the gap's end is said with its text.

*Changed (P198's second half by run, 2026-12-02, the harness's reading of rr33's records):* P198 grouped the gap's
lines by function, so setScoutJobData_JEDI's two runs -- the step's at 14:34:03,307 and another call's at
14:34:49,008, after setScoutJobDataToTasks_JEDI's line in the same millisecond -- read as one span to 14:34:49, as if
the step's call printed then.  The lines are now cut by mark into runs and by function into passes; a call between
the gap's two lines that no loop there holds runs once in the turn, so its first pass is the step's and a later one
another call's, as is a function the calls do not reach; a pass beginning before another call's first line is the
step's, and only those after it are said "not told".  Lines of one millisecond keep their file's order (the last
before 3934 is updateJobMetrics_JEDI's 'start tags=walltime', not its 'done' of the same stamp).

*Changed (P198's step's-call premise, 2026-12-02, the harness's reading of x10d-s2):* which run of a once-called
function in the gap is the step's call is not in the lines (no process id); it rests on timing -- setScoutJobData_JEDI's
first run begins 0.001 s after 3909's line, and the step can wait between 3909 and 3931.  The output now says it
under the step's call as a premise, with the interval, so a reader can weigh it.

*Changed (P201, 2026-12-02, tmaeno's OK; the investigator's walk-w55 rec. 2 and walk-w58's after-section):* P194
asked the inbound handlers by the row's files' lfn and dispatchDBlock alike, and where one handler printed nothing
(process_file_callback, its configuration maybe gating it) read every name's absence as not read.  A handler that
did print then may say more: `_names_printed` evaluates its print row's path conditions that read a name its
GuardFrom takes from the message alone (process_dataset_callback's dsn, 89: dropped unless it ends _dis<N> or
_sub<N>) with that name bound to each asked string -- the names it would print and none came are said as not
reported by the outside then (`quiet-partly-read`, counts only: a block name may hold a person's name); the quiet
handler's rest stays not read, and the END kind is kept.  re.search needs the shared evaluator's part EV (the map's,
built on pin s); without it the test reads UNKNOWN and the output is as before.  `_handler_rows` is shared with
`_handlers_printed` and catches OSError (a file outside the corpus).

*Changed (P199 (b2) on the map's KB, 2026-12-02, tmaeno's OK of P199's rest; the map's KB, codemap-xlix ddac710):*
KB keys an insert waker's route by the rows its key parameter is handed (`Waker.keyed_by`) and says each way that
ends before rows (`Waker.keyed_stops`).  Two readings follow.  A keyed reader refused a route wherever its `selects`
lacked the asked pair, also a reader that selects on another table: KB keys sendCommandTaskPanda's retry and incexec
by RecoverLostFilesCore main's 221, which selects output datasets and takes tasks at any status.  `_selects_other`
refuses only where the reader selects on the question's subject and never at the observed value; no output moved
(retry's route is an endpoint's; x110k, six singles).  An open route now says the stops of its outermost function's
way (`_route_key_stops`, `command-unkeyed`), the insert's own columns' (made here, a field of self) left out:
NT-exhausted-stuck's kill from cancel_target:674, whose step_spec has no caller placed (workflow_core.py:563 calls it
through a plugin whose class is not declared).  Open: P199 (b2) itself -- the rows say no workflow step targets the
task (the harness's hand round, read 2026-12-02 16:09:21 by the database's clock), but the route is keyed by no rows
until the map places that call (its part PL), so the kill route stays open and the END plain.

*Changed (P197 and P199 (b3), 2026-12-03, tmaeno's OK of the designs; the investigator's walk-w57 1 and walk-w58; the
map's SA, GB, PC and FC, codemap-xlix 5b334e0):* P197: an attribute's END in its writer's shown run stopped at the
writer (NR-T mergeWalltime at setScoutJobData_JEDI:1217), though its value came back through a call.  `_through_call`
reads the column's SetFrom sources through the writer's own call at the inputs a callee's guard decides
(GuardFrom.calls), each guard read on the value its kept print holds in the pass (GuardFrom.kept_printed):
getScoutJobData_JEDI's 948 held on maxWallTime 38 (1140's extra, stored at 943), so 949's 0 was taken.  A callee the
writer calls more than once, its print in the pass as many times, is read by the calls' order
(`_callee_print_of_call`, a premise said); a guard over the read guard's store is not said (941 over 943); the others
are said not read (954's preset, which the same pass wrote at 1192: a further part).  P199 (b3): an endpoint's client
caller whose every corpus caller is a file channel's reader, or nested in one (`_client_channel`), is said with the
channel's writers: an endpoint writes from outside; any other is not read and keeps the route open (UserIF's
put_file_recovery_request, the legacy server's, which the map's endpoints do not read).  NT-exhausted-stuck's END
stays plain: the kill from cancel_target waits on the map's PL, and the legacy writer is not read.

*Changed (P203, 2026-12-03, tmaeno's OK of the designs P202-P204; the investigator's walk-w59 2; the map's WC,
codemap-xlix 8e1fd27):* P58's reading of an object's last store said "where its arm ran (its path's tests); else as
its row filled it" without reading the tests.  `_arm_path_read` reads each: a test whose GuardFrom reads its name back
to one literal (2257's `not to_skip`: 2237's False alone reaches it, 2251's True leaving by 2253); a test on an
attribute of a parameter the function annotates with a spec class, read on that class's row the question's row
references (`_guard_by_spec_attr`, P43's way for an attribute; the row asked, place row, where the rows file lacks it);
and a test the caller of the call the store ran in decides by dropping the object (`_drop_read`, the map's
GuardFrom.at_conditions / at_exits: 2268's `to_skip = True` would leave by 2290 or 2289 to 3363, which drops the
task, and the job was made from it, so 2266's `tmp_res is None` is false where the place's other tests are read
true).  All true: the arm ran and the row's own value is no way; one false: the row's own value, the store not run.
NR-J prodUserName's task row is not in its rows file: the label test is asked (the harness's round, on tmaeno's OK),
the reading as before until it is laid.

*Changed (P203 on rr34's task row, 2026-12-03, the harness's round on tmaeno's OK):* with NR-J prodUserName's task
row laid (rr34, read 2026-12-03 05:50:28), the step says 2272's arm ran -- 2257's not to_skip by 2237's False alone,
the label test on the row, 2266's tmp_res is None false by the drop at 3363 -- and the row's own userName (2131) is
no way.  Three readings were made exact: a path test is read by the GuardFrom on the way to the arm first (the same
text is tested at 2241 too, with no arm); the row's fetch time is said (the row is as read now, the task done: its
label taken as unchanged since the job was made); the place's True is said handed back under the caller's name.

*Changed (P203's drop by exit kind, 2026-12-03, the investigator's check of P203's output, walk-w59):* the drop
clause said 2268's True, "handed back as to_skip_task, would leave by raise at 2289, return at 2290 to 3363": a raise
is not handed back.  `_drop_read` says each exit by its kind: a return hands the flag back to the caller's drop (2290
to 3363); a raise leaves the call with no return (2289, in no try of _check_task_with_unprocessed_inputs, reaches
getTasksToBeProcessed_JEDI's except at 3539).  The object came back by 3360's return, so neither way ran; the
reading stands.  Open (asked of the map): the map's raise exits (WayExit) count a raise a try of its own function
can catch too; P203 reads every raise exit as leaving the call, so such a way would be read shut where it stays open
(no case now).

*Changed (P203 reads the map's WR, 2026-12-03):* the map's raise exits (WayExit) no longer hold a raise a try of
its own function takes (WR: the run goes on in the handler); a raise under a handler the map cannot read (a class
not resolved) carries `open_handlers`.  `_drop_read` takes a raise exit as leaving the call (no return) only where
it has none; a place with a raise that has some is left undecided.  The open point of the entry above (a raise its
own function catches read as leaving the call) is closed by WR.  NR-J prodUserName's step 2 is word for word as
before on wrs (2289's raise has no handler in _check_task_with_unprocessed_inputs).

*Changed (P204, 2026-12-03, tmaeno's OK; the investigator's walk-w59 3; the map's LR):* a value way the map gives as
a call's result (P83 (b2)'s ways) is run on rows the rows file lays.  `laidrun` takes the laid answers (the rows
file's `answers` and its hops', by the function asking: NR-J gshare's get_shares, 40 rows of GLOBAL_SHARES from a hand
round), finds the map's records whose return is the way's value (asked "returned" on its route, their def choosing
it: EntityModule.get_share_for_task at TaskBuffer 2101), and hands each the object the way hands it, read back through
the map's ParameterFroms to the object the outer function built (extractCommon's taskSpec): its fields the store
changes whose arms run on the task params (heldcol), a store of anything but a key of the params or a literal not read
(the map's F1: 234's site), a field no store runs for taken as None (the constructor's value, which the map does not
read).  `_computed_ways` keeps a way whose run gives the value and says it, and drops one whose run gives another; the
END says the run, the params' and the rows' fetch times, and the map's premises (a fresh proxy, reload_shares' store,
the laid rows' order).  NR-J gshare's stage 3: extractCommon:501 wrote 'User Analysis' as get_share_for_task gives it
on the laid rows.  Open: a record's reads miss a callee's that stops (task.processingType; the run still says a field
it reaches unhanded); an object made by its constructor's run would replace the None taken.

*Changed (P202, 2026-12-03, tmaeno's OK; the investigator's walk-w59 1; the map's LR):* a guard testing the arm's
parameter's own field against literals (`_accepted_literals`: `in`, `==`, `is` and their negations), where the
subject's other arms copy another class's column onto that object (P83 (a)'s `_copied_off`, kept in `_copies`), is
read in H3 after P43 by what that column's writers can write on the rows the rows file lays for its hop
(`_guard_by_copied_column`): each literal asked of the writers as H1 asks a value (the empty string as None: Oracle
stores it as NULL), less P40(a)'s calls handing another value, arms not reached, P83 (b)'s ways off (P204's run on
the laid rows among them), and a write that runs only under a condition the map asks as a "condition" run false with
the value (`_shut_by_condition`: reassignShare's 444 `not self.is_valid_share(gshare)` run on the laid GLOBAL_SHARES
rows).  None left for every literal: the guard reads as the copy never holding one, the writers and why each went
said.  A literal the map gives no writer for decides nothing.  NR-J gshare's stage 1: insertNewJob 3135's
`job.gshare in ("NULL", None, "")` read False (extractCommon:501 off by its ways, reassignShare:477 by the condition),
3136 excluded, two arms left (doGenerate:1301, doGenerateBuild:1999).  Premises said: the empty string read as NULL, no
other writer storing an emptied value, the object taken as carrying its copy (another way into insertNewJob, not
through a copy arm, is not read).

*Changed (P202 / P204's said premises, 2026-12-04, made correct within their OK):* a way P204's run drops (P83 (b))
now says the run's inputs as a kept way's END does (`laid-run-inputs`: the object's fields from the params as fetched,
those taken as None, the laid answers' fetch times, the map's premises); P202's condition run says its laid rows taken
as they were whenever the write ran, with the map's premises; and P202's asks, held quiet while they may read nothing,
are said in their steps' own words before the guard's reading they make (one ask for None and the empty string,
which is asked with it).  The guard's line had named each dropped writer by its step alone, leaving out the laid
GLOBAL_SHARES rows the drops rest on.

*Changed (P204 / P202: a run's unreached selects, 2026-12-04, made correct within their OK):* a run on laid rows
now says the selects the map gives its record (`Runnable.laid`) that it did not reach (`laid-unreached`), in P204's
inputs and P202's condition run alike: on laid rows the map's run asks the reader at each select it reaches and
refuses one unasked or unanswered (its value then unknown), so a run with a known value that never asked a select
did not reach it.  The reader's Laid is one across the runs for each class the record is bound to
(get_share_for_task: two DBProxy classes), so a select is said unreached only where no class's run asked it.
NR-J gshare's get_share_for_task run gives 'User Analysis' without reaching get_rtype_site
(entity_module 712): the reader may ask whether that read ran, the task's params holding a site, and the END did not
say.  The laid-order premise ("no ORDER BY fixes it") stays as the map gives it: a run cannot tell where the order
does not decide its value, and no stage needs it (the map's LO, need 0).

*Changed (P197 / the KB line's words, 2026-12-04, the investigator's u65 W38, made correct within their OK):* a
callee's guard P197 leaves unread now says why, by the map's GuardFrom.kept_printed: where the map keeps no print of
the value its names had at the test, "the map gives no print of the callee keeping the value ... had at the test"
(`callee-guards-not-read`); where it keeps one whose records in the pass gave no value the test reads, "not read on
the pass's records of" that print's item (`callee-guards-print-not-read`).  Both had said "no print of the callee
holds" the names, which was false: getScoutJobData_JEDI's 1140 prints `str(returnMap)`, but after 955 / 958 may change
it, so it does not keep the value 954's test read (NR-T mergeWalltime; mergeRamCount's 286, 1004 and 1011 are said
the same way, the map keeping no print for them either; so is NR-J prodUserName's clean_user_id at 81).
The KB line (`command-unkeyed`) says a route's key "not read back to rows, its ways ending before them", as the map's
Waker.keyed_stops gives it: "read to no rows" read as rows read and none found (NT-exhausted-stuck's cancel_target).

*Changed (P206, 2026-12-04, the investigator's u65 question 5, WJ-activated-stuck 4; tmaeno's OK):* P192's END said
"what the requests asked is the outside's", but a request whose terms the row met could still have taken other rows
ahead of it: get_jobs_db's select at 2405 returns the first rows (`<= :njobs`) of jobsActive4 at activated, by its
order -- a reading inside PanDA that no record or code rules out.  The END now says that branch as its premise
(`outside-capped`, `a-capped-read`): "taken that no request whose terms the row met took other rows ahead of it:
get_jobs_db@2405 returns the first rows (<= :njobs) by '...' or 'pandaid asc' (the map's limits and order_by)".
`_capped_reads` takes, of the movers P192 gives that select the row (not by its key), the map's read sites of each
that read a table of the row's, cap their rows (`limits`) and do not refuse the row's value (`_selects_other`);
get_jobs_db's 2516 / 2542 / 2636 cap nothing.  Of u65's cases only WJ-activated-stuck's END moves; NT-exhausted-stuck
(reactivateTask, taking the row by its key) is unchanged.  Not read: which rows the requests in the stay took, or
their terms against the row's values (the outside's request, not in the records).

*Changed (P209a, 2026-12-04, walk w62's W40, XT-staging-late; made correct within P14a / P124's OK):* the END on a
row a waker's command made dropped ways in it never read.  P14a's loop over the ways that are no request stopped at the
first whose runs were not read, and the words then named only the requests and the open ways
(`through-requests-or-open`); with no request way and two or more ways, they were empty (`through-no-one-entry`).  On
XT-staging-late the resume command's END named v1/task/resume and TaskBuffer.py:90 alone, though DataCarousel.py:3329
(resume_tasks_from_staging) and TaskRefiner.py:436 were not ruled out.  Every such way is now read, and each not ruled
out is named with its state (ran for the key around the write, or its runs not read): with requests,
`through-requests-or-others`; without, `through-ways-left` or `through-one-way-left` (the ruled-out ones said);
where every way read ran for no such key, `through-every-way-ruled`.  "A request made the row" stays only where every
other way is ruled out.  Not read: which named way made the row (P209b reads the writing run's own lines, after
tmaeno's OK).  P209b (an entry below): the ways the writing run's own lines rule out are no ways left.
Measured on x118a (tree-QX118A, the map's qm4, 67 runs): no line moves by P209a.  The five that move against x115e
are QX116A's W38 words (NR-J prodUserName, NR-T mergeRamCount, NR-T mergeWalltime), its KB line (NT-exhausted-stuck)
and P206 (WJ-activated-stuck).  XT-staging-late, not in that set, was read by the single x117a-x6: its END now names
the request, TaskRefiner.py:436, DataCarousel.py:3329 and the open way TaskBuffer.py:90, none of their runs read.

*Changed (P208, 2026-12-04, walk-w60 section 2, NT-prepared-late 5; tmaeno's OK; the map's MD / SH / SI, b18692a6):*
S1 said the take's process was replaced (`the-take-s-process-replaced`), not what ended it.  It now says the ways the
map gives for that process to end (`_what_ended`, `what-ended-the-process`).  The process is the start whose own
process runs the selecting function, a module dispatch narrowed to the module the map names for that start
(`ModuleDispatch.named`, `_dispatched`: JediMaster.start's 130 to PostProcessor; every candidate where the start is
not known).  Its ways: the kills that name its start (P193); kills of their own group made in it or in the process
that started it (JediMaster.start:173, the knight in the master's group a premise); kills a signal handler it keeps
runs (catch_sig's kill_whole:187 on SIGINT / SIGHUP / SIGTERM, by `SignalHandler.kept_by`, with its premise); its own
ends (`process_ends`: launcher's end at 38; a raise uncaught at 32-38, its traceback to the stderr redirect of the
starter's script); and a kill from outside PanDA.  Each kill comes with the prints the map gives before it, or "the
map giving no print before it" where it keeps none (start:173: `KillWay.prints` holds only a caller's).  The clause
begins "what ended it is not read": the master's stdout / stderr (rr36's record) are not read, since the map gives no
print row in them.  Bare print() calls, a kill's own prints and an uncaught raise's traceback are asked of the map;
the second step reads rr36 when they come.  Step 2 (an entry below): stderr read from rr36, stdout asked anew.

P193's process tree (`_process_tree`) entered a thread start's target on its own, as every class: TaskRefiner.start's
`thr.start()` into WorkerThread.run reached every agent's runImpl, so every knight's process ran PostProcessorThread's
(x119a-s1 named all seven).  A thread start is no longer cut: the map's closure follows it as the class it runs
(`runs_as`), and only a thread target the closure does not reach is entered as before.
Measured on x119a (tree-QX119A = the map's b18692a6 with these files; lis / lid, and qm4j for the j case, no lij being
built; 67 runs) against x118a: only NT-prepared-late's END moves, by the P208 clause naming start 130 alone (= single
x119a-s2).  No P193 line moves with the thread change.  Not read: which way ended the process, and who sent a signal.

*Changed (P207, 2026-12-05, walk-w61, NJ-defined-late 7; tmaeno's OK; the map's HL / RS, codemap-li 99cb8ea3):*
L2 said `did not run` for a late mover read off the history alone, its logs not asked (K15), though the hand
explanation has it run.  The stay's writer handed the row to a thread that reached the mover and stopped in a call.
It now reads that run (`_handed_run`) in that branch of `_late_absence`, in five steps.
(a) The write that began the stay: of the arms writing the stay's value, the one read within a second of the start
row, on the row's host (`_stay_start_write`, as P132 reads it, asking nothing).  Then a start its writer's caller makes
after its call into it, whose target's tree reaches the mover (`_handed_starts`): resetDefinedJob:405 <- reassignJobs'
call at 1200, its thread starts at 1217 / 1221 into Setupper.run.
(b) The key's lines in the logs that target's start-time-marked run prints into (`_timed_run_logs`: RunStart.key
`time`, with the runs over it, HL), on that host, from the write to the move, as the asked lines alone (P107's form).
(c) The first run whose mark is at or after the write, by its mark's own lines from its start to the move.
(d) P55 (`_stopped_in_call`) on that run: its last line is the mover's 217, the next statement calls activateJobs
(218), and 219 is not in the run.  The verdict becomes `ran and stopped`, with the writers the call reaches
(`_call_reaches`: activateJob:72).  After the movers, a line gives their verdicts here; each did not run, so the call
did not reach the row.  The mover is not fed to `_late_ran`: no S2 / S3 starts, and the END stays P9's.
(g) R1 and R2: the run's last line is in a rotated file of its log on that host, stamped after that file's own mtime
(`recorded._File.mtime`, the covers' end less `margin_s`; `Log.files`).  The next file, read whole for the run's mark,
holds none of its lines.  NJ-defined-late: 10 s after panda-setupper.log's rotation (mtime 08:13:50), the next file
searched to its rotation the next day.
R3 (a rotation stop the map ties to the run's process) waited on the map's ES (which service runs an entry); P207 R3
(an entry below) reads it.
Where the hop stops it says why, once a start of the writer's caller reaches the mover: a start only at or before the
call; the run not marked by its start time; its asks kept (ASK_CONTEXT); no run naming the key on the host.  Nothing
is said where no such start reaches the mover.
Not said as built: a mover of the same run that ran and returned keeps `did not run`, its history reading.  P55 does
not read it stopped, and no rule here read `ran` off its lines in the run.  P212 (the next entry) reads it.
Measured on x120m (tree-QX120A = the map's 99cb8ea3 with these files; lss / lsd, and qm4j for the j case;
67 runs) against x119a: only NJ-defined-late moves -- update_jobs' line and the line after the movers; the END is
P9's as before, and the asks are the same.  No other case says a P207 clause.

*Changed (P212, 2026-12-05, after P207 on NJ-defined-late; out/gm/p212-design.md, tmaeno's OK):*
After P207, four movers the handed run reached still said `did not run` on NJ-defined-late, though their own rows were
in that run: the plugin's run, assign_dispatch_data_blocks, correct_lfn and setup_destination.  The history reading
behind the label is right (no arm of theirs wrote the row in the stay); the label was not: they ran in the run that
took the row, and came back.
In P207's hop (`_handed_run`), where P55 reads the run stopped in the mover in no log, the matcher's placed rows of the
mover in the run are read (`_placed_before_more`: `Seen.unambiguous`, a record one row of the mover reads and no other
function prints whole, K42).  Where a line of the run follows the last of them, the verdict becomes `ran, wrote no
row` (`ran, moved no row` where the history is P170's), and the line says the run, the rows with their first and last
times, and the run's last line: so it came back.  The mover is not fed to `_late_ran`; the END stays P9's.
`_handed_run` now returns its verdict (`ran and stopped`, `ran, wrote no row`, or None) in place of a bool; both new
labels are in RULED_OUT and the movers' `left` list, and the movers' JSON spells them without the comma.
Placed rows, not every hit: the plugin's run lists 101, 112, 121, 129, 206, not 205.  Its 205 (`{bunch_tag} took
{n}sec`) is also read by its 112 (`debug(bunch_tag)`, a bare variable), so K42 places that record to neither row.
Not claimed: that the mover worked on this row (the run held 459 jobs; the history says no arm of it wrote this one);
that a mover with no row placed in the run did not run (setup_source has none there, though the plugin's 129 says
it is being run).
Measured on x121m (tree-QX121A = tree-QX120A with these files; lss / lsd, and qm4j for the j case; 67 runs)
against x120m: only NJ-defined-late moves -- the four movers' lines; the END is P9's as before, and the asks are the
same.  No other case says a P212 clause.

*Changed (P207 R3, 2026-12-05, NJ-defined-late; P207's OK; the map's batch 1 ES / RS, codemap-li 3d32dc7b):*
P207's rotation clause said the map ties no rotation's stop to the process the run was in: the map named no service
for a start under an endpoint.  The map now gives each process start the services its process runs in
(`ProcessStart.services`: `ServiceRun`, routed or started in), and each rotation stanza its stops' reach
(`LogRotation.stops`: `RotationStop.reaches`, each a `StopReach` with its process, the signal sent first and the units
via).  R3 (`_rotation_tie`) reads them for the run's log: the stanzas one of whose globs' basenames matches the log
name, and the processes the run's starts run in.  Where one stop reaches every one of those processes, the clause says
the stanza, the stop's line and command, the processes and how the starts run in them, the signal and the units via,
then the premises of both (deduplicated, printed as the map writes them), taken of the host the run printed on.
Otherwise it says which is missing: no rotation of the log, no service for the starts, or the processes the stops
reach against those the run's starts ran in.
NJ-defined-late: panda-setupper.log is under /etc/logrotate.d/panda*:4 (/var/log/panda/*log), whose line 12 stops
panda.service; that stop reaches panda_httpd.service:11 (PartOf), SIGTERM first.  The starts at TaskBuffer.py:1217 /
1221 run in panda_httpd.service:11, started in job_api.reassign's routed process.
Not claimed: that the stop ran at that rotation (the stop's own log is not read; R1 / R2 read the time: the run's
last line is 10 s after the rotated file's mtime, and the next file holds none of its lines); that the host ran these
units then (the premises say what the map read, and when); that the stop is outside PanDA, so that the stay's
explanation ends there (not read here; the END is P9's).
Measured on x122m (tree-QX122A = the map's 3d32dc7b with these files; lbs / lbd, and lbj for the j case; 67 runs)
against x121m: only NJ-defined-late moves -- update_jobs' rotation clause, now tied (= single x122a-t1); the END is
P9's as before, and the asks are the same.  No other case moves with the map's batch 1.

*Changed (W41, 2026-12-05, the investigator's findings-hops, the NR-J VO value case; a defect in P83):*
P83 went on to a copy's question (what wrote the copied value there) in H1, before H2 read which arm wrote.  On the
NR-J VO case H1 read doGenerate:1252 (and the build / prepro twins) as a copy of the task's vo, and H2 then chose
insertNewJob:3088 (userVO), which wrote the value last.  The next (JediTaskSpec.vo) stayed, with its rows ask: a
question about a value the row does not hold.
`_which_wrote` now wraps H1 / H2 (`_which_wrote_h`): `_copied_off` says the copy in H1 as before and keeps its next
pending; `_copied_next` goes on to it after H2 only where H2 chose the copying arm, left it among others, or stopped
before choosing.  Otherwise it says H2's answer and that the copy is not gone on to.  Arms are matched by file name,
function name less its class, and line (H2's arms are spelt both ways).  A nested reading's copies are its own.
P202's record of the copies (`_copies`) is unchanged.
Measured on x123m (tree-QX123A = the map's 3d32dc7b with these files; lbs / lbd, and lbj for the j case; 67 runs)
against x122m: 3 of 67 move, END unchanged.  NR-J VO: H2 chose insertNewJob:3088, so the copy is not gone on to; its
rows ask goes (1 -> 0; = single x123a-t1).  NR-J cloud (H2 left doGenerate:1248 among four) and NR-J gshare (H2 left
doGenerate:1301 and its twins with insertNewJob:3136): the copy is gone on to after H2 instead of in H1, its read-on
the same (cloud's 13 log asks, gshare's END at extractCommon:501).

*Changed (P208 step 2, 2026-12-05, NT-prepared-late; P208's OK; the map's batch 2 PR / KP / UT, codemap-li ca48fb44):*
P208 said the ways the map gave for the replaced process to end, and that its redirected streams were not read: the
map placed no print in panda_jedi_stdout.log / panda_jedi_stderr.log, gave an uncaught raise's traceback no row, and a
kill made in its own block no conditions.  The map's batch 2 gives print() calls as prints placed in a stream
redirect's file (PR), a kill's own conditions and prints (KP: JediMaster.start:173 when `not knight.is_alive()`,
printing 172 before it), and an uncaught raise's rows (UT: 'Process Process-{n}:' then the traceback, to the stderr
files the start's entry is redirected to, with their premises).
Now a kill is said with its conditions, and an uncaught raise with the map's rows and premises, which replace the
querier's own reading of the stderr redirect.  Each redirected stream file of the start's entry where the map places a
print, or an uncaught row prints, is read (`Rerun._stream_read`) on the take's machine from the take to the next
selection under another mark, at most PROCESS_END_AFTER after it (P193's window), by each print's longest literal and
the uncaught rows' traceback line (a wider search than their 'Process Process-{n}:' header).  A line found is named by
the print whose pattern its message holds, the one with the most literal text where several do; an unstamped line
counts where its file covers the window.  Asks the records do not answer are kept and said; the END stays.
`recorded._record`: a recorded head with no stamp keeps its line whole as its message (stamp ""), where it took the
first 23 characters as a stamp; no recorded head outside records-a had none (2026-12-05).
NT-prepared-late: stderr is read from rr36's record (its 'Traceback' over the file covering the window): no line.
stdout is asked: rr36 asked it by the minutes 07:08 to 07:11, which hold none of the prints' literals, and the window
runs to 07:19:15.
Not claimed: that a line found is the replaced process's (no pid is matched to the take's mark), nor which way ended
it.
Measured on x125m (tree-QX125A = the map's ca48fb44 with these files; lcs / lcd, and lcj for the j case; 67 runs)
against x124m: only NT-prepared-late moves (= single x125a-s1, its wording since) -- start:173's condition, the
uncaught rows and their premises, stderr read (no traceback line) and stdout asked (one ask of 10 literals); the
END stays, asks 0 -> 1.  The map's batch 2 alone (x124m against x123m) moved the same clause only: start:172 and
launcher:37 as prints before the kill and the end, and panda_jedi_stdout.log out of the files said not read.

*Changed (P209b, 2026-12-05, walk w62, XT-staging-late; out/gm/p209-design.md, tmaeno's OK; the map's LA / ES and
ServiceProcess.service, codemap-li 0d91d94f):*
P209a named every way into a waker's command not ruled out, and said which of them made the row was not read.  The
writing run's own lines are now read first (`Rerun._own_lines_ways`), and a way they rule out is no way left: it is
neither read for its runs (no ask) nor named among those left, and is said with the rule.
(a) A value.  A statement of the writer the map gives each route's handed values for (`PrintStatement.handed`),
printed in the writing pass with one set of values, prints in a hole the map ties to one of the writer's parameters
(the hole's `sources` of kind parameter) a value other than the literal or default a route hands: that route is out,
and a way is out where every waker route ending at it is.  A hole tied to two parameters, a value handed as an
expression, or a route the map gives no handed values for is compared with nothing.  Premises said: the hole printed
the parameter as handed, past the calls on the way and not by its other sources (compact_dn: dn past clean_user_id at
3943, not CoreUtils.py:84 / 113 / 114), and a literal prints as its str().
(b) A service.  Every process the way's entry runs in (`_entry_services`: an endpoint's `services`, and each start's
whose own process runs the entry's function) is of a service (`ServiceProcess.service`) that writes not the log the
line is in (`log_file_services`).  Said with the map's premises of each run and of the log.
Where every way would be ruled out, a premise fails: said, and none is ruled out.  Where one way is left and the map
leaves it open, it is said with the open way's words (`an-open-way-alone`); where the ways left are all endpoints',
P14a says every way left, not every way in, is an endpoint's.
XT-staging-late (single x127a-s1 on lpj): TaskRefiner.py:436 is out by its dn, task_api.py:207 by its service
(panda_httpd.service:11, the server's; panda-JediDBProxy.log is jedi's alone); DataCarousel.py:3329 hands all six
printed values.  Left: DataCarousel.py:3329 and the open way TaskBuffer.py:90 (__getattr__'s forward), which neither
rule reaches; asks 2 -> 1 (TaskRefiner.log's gone).  So the END still says which of the two made the row is not read.
Asked of the map (to-map-p209b-forward.md): the calls that can hand the forward an owner's name (393 owners carry that
open way on lpj).
Not claimed: that DataCarousel.py:3329 made the row (the open way stands), nor anything of a value a route hands as
an expression (the API's dn).
Measured on x127m (tree-QX127A = codemap-li 0d91d94f with these files less the two wordings above; the map's lp dumps;
67 runs) against x126m (the same with the files as committed before): 2 of 67 move, asks 0 -> 0, the rest unchanged.
NT-staging-late: TaskRefiner.py:430 is out by its dn and task_api.py:192 by its service (panda-JediDBProxy.log is
jedi's alone), so the END says the command came by the one way left, DataCarousel.py:2886, a way the map leaves open
(before: by a request to v1/task/resume or by that way, which of them not read: P124); TaskRefiner's runs are no
longer read around the write.  NT-exhausted-late: DataCarousel.py:2886 is out by its service (panda-DBProxy.log is
the server's alone), so the request to v1/task/retry is the one way left (before: the same request, DataCarousel's
runs read for no such key around the write: P14a).  Reading these two found the two wordings above; singles on
tree-QX127B give them (x127b-s2 / s3), and XT-staging-late as x127a-s2 (x127b-s1).
NT-staging-late's END rests on the map's ways in being every way in, the open one included.

*Changed (P20, the investigator's u11 NJ-merging-late 2, 2026-11-19, delegated design):* the ways the moving run of a
late value came in by are read by the parameters it printed over the whole way, not its first call alone
(`Rerun._ways_in`): a way handing another literal is not its (G-5's reading); a way ending at a binding no literal is
(a dict), in the function of the way's outermost call, under a guard naming a parameter of that function, is
lengthened by that parameter's ways, less those whose literal makes the guard false (`guarded_ways`, the guard's other
atoms unknown); a way around a cycle stays.  The hop up from an absent hop-1 caller keeps to those ways
(`_outer_on_ways`): a call only ways ruled out go through goes, said; a call on a kept way into a function printing
nothing is read with the call on that way into it.  NJ-merging-late's updateUnmergedJobs printed async_params as a
dict at 1177: of archiveJob's callers, killJobs (1131) and archiveJobs (827) hand None; TaskBuffer.py:656 makes the
dict only where async_dataset_update holds, which adder_gen.py:472 alone hands True, so the hop goes through
TaskBuffer.updateJobs to AdderGen.process_job_report, asked by the merge job's key (its log, panda-adder.log, is not in
the records).  `prints_key` reads the map's run marks too: the Adder's mark is '{}' holding JobSpec.PandaID, the key
alone before every line.  `_key_columns` gives the class's identity columns for a key no column of the row holds (H-4's
merge job key), where it gave none.  *Not read:* whether a caller off the moving run's ways could have moved the row
earlier (U2 reads the moving run's caller's earlier passes, as G-5); the cycle's way (updateUnmergedJobs:1253 calling
archiveJob on another merge job's unmerged job) stays a branch.

*Changed (P20's rest, the investigator's u15 NJ-merging-late 4, 2026-11-20, delegated design; rebuilt on the S step's
ways):* where U2 reads that a caller ran on the row in the stay only in the pass that moved it on, and the name its runs
hold the key in -- its run's mark's key hole (`RunKey.expression`: AdderGen's `str(self.job_id)`) -- comes in, by the S
step's ways (`caller_key_ways`: `sources.field_ways`, then `sources.param_ways` from the constructor's parameter), only
from the rows of selections the map's `wakers` insert, or from an API's request (`agents.rows_handing`), A2's reading is
made for the caller (`Rerun._caller_waker_turn`, `_waker_reading`): its wakers' writes for the key its runs were asked
by (H-4's, the merge job's), from the object's birth where P14 read it inside the stay, to the move.  AdderGen's job_id
comes from listJobOutputReport@2401's rows through the Adder's lists (add_main.py's `add` and `pop`, the map's
`held_elements`), and from pilot_api.update_job's request at 711.  The END names the last write before the move:
NJ-merging-late's process_job_report ran on the merge job after insertJobOutputReport (or updateEventRanges,
updateWorkers) wrote its Job_Output_Report row, and that pass archived the merge job and moved the unmerged jobs.
*Premise:* the API's request is another way in, not read.  A way ending anywhere else (a constant, a field not
followed, a call) reads nothing.  The first build read the selections from the map's `crosses_to`, which does not say a
selection's rows are the only way in: NT-toincexec-late took getConfigValue@355's rows as handing TaskCommando a task
(withdrawn before commit).

*Changed (P49, 2026-11-20, the investigator's u5):* a caller shown not to have run on the row (window searched whole,
every log asked, its marks holding the key), past the hops read and with no reading of a moving pass through it, of a
value that moved, and with no pass of it ending at the move or later either, is excluded: no way through it took the
row, as a mover with no pass in the stay is.  It stopped on what made it run on the row.  NT-assigning-late's
doActionForReassign (AtlasProdWatchDog, no line of the task in the stay; the hand reads it so), NJ-defined-late's and
NJ-pending-late's update_job.  Not so: a caller with a pass at the move -- the one that moved it, whose not running
before is the question (NJ-starting-late's run, NJ-merging-late's updateUnmergedJobs: a first build excluded them, and
NJ-starting-late's whole run read as ended, its P45 stage hidden) -- nor a stuck value's caller, whose not running on
the row is what kept the value (MT-scouting-stuck, MT-exhausted-stuck, NJ-transferring-stuck): those stop as before.
*Changed (P78, 2026-11-21, the investigator's u18):* at hop 1 too, before U1 goes up to its callers: every way from a
caller of it to the mover goes through its calls, so none of theirs took the row either.  NT-toincexec-late's and
MT-toincexec-late's retryChildTasks_JEDI, whose one pass on the task began after the move, went up to retryTask_JEDI,
the mover itself; there the pass that moved the task was read as calling retryChildTasks_JEDI to move it, and its
wakers were asked (a stop, and on pin m an ask).  The stage (TaskCommando's worker ran four other tasks one after
another before this one) is the other branch's reading, runImpl's (C) end.  A caller at hop 1 with a pass at the move
goes up as before (NJ-merging-late's archiveJob, NJ-starting-late's process_job_report).
*Changed (P78b, 2026-11-21, the harness's review of P78):* P78's evidence was the wrong row's.  retryChildTasks_JEDI
hands retryTask_JEDI the jediTaskID of the children its select at 5471 picks by parent_tid (cJediTaskID at 5508), under
a logger tagged with its own parameter, the parent's; the pass its mark found for the key was the key task's own pass
as a parent, which retryTask_JEDI runs after moving it.  So for a task with a parent P78 would find no pass at the move
whatever the parent's pass did.  Now a caller every call of which hands the mover the key from rows of its own select
picking by another column than that key (the map's `parameter_froms` of the mover's key parameter, a `rows` source of
the caller's through the call; the select's `keys`) is not asked by its mark: the select's conditions every build holds
are read on the row -- false all the window (retryChildTasks_JEDI's `parent_tid<>jediTaskID` on a task that is its own
parent: both toincexec cases' rows), the branch is excluded, no way through it took the row; else it stops, its run on
the row as a child (the parent's mark, through parent_tid) not asked.  It applies wherever U2 reads such a caller, not where P78 alone
does: on T138 also MT-exhausted-stuck, whose retryChildTasks_JEDI branch stopped on S3 over the passes its mark found
-- the task's own passes as a parent.  A stuck value's U2 has no L2 question, so the select's conditions are read on
one made of U2's window and the observed value (the first build read none there and stopped, not asked); the task is
its own parent, so that branch is excluded as in the toincexec cases.  A select picking by the key itself
(getTaskWithID_JEDI's) or a call handing its own parameter is read as before.  Two columns of the row's own class
compared in a condition (`=`, `<>`) are read on the rows file's values.  In the map 12 calls on each pin hand a key
column from a select of the caller's that is not marked as the same rows, the caller having a parameter of that name;
of them the child selects (retryChildTasks_JEDI, killChildTasks_JEDI, kickChildTasks_JEDI) and ContentsFeeder's
parent_tid pick other rows.

*Changed (P48, 2026-11-21, the investigator's W3 / u19 P48, delegated design; the map's read site order_by / row_loops
and TurnKeeps / FallOff names, codemap a13230f):* M3(a)-cap took the first selection below the cap as the take, so a
selection that returned the cap could not take the row.  Where the capped statement orders its rows (its read site's
`order_by`) and a loop over its rows (`row_loops`) prints the row's key on every way of its turn (`_way_first_prints`;
getTasksToRefine_JEDI's orphan rescue sqlOrpS@1369, `ORDER BY tabT.modificationtime`, `rownum<1000`, loop 1374
printing 1378's `:jediTaskID`), a selection at the cap took the row where its call printed such a line for it: the row
ranked within the cap by that order (`Rerun._ordered_turns`, `agents.cap_take`'s *ordered* / *printed*).  A call is
its span on its machine (`agents._call_span`): from the count before it in its cycle, or, the first of its cycle,
from the last count of the machine's previous cycle of the same width, to its own count.  Each earlier selection of
the row's place that returned the cap printed no turn of the row's -- the cap rows ahead of it -- read in the
selecting function's runs of the key on every machine, asked only when a selection at the cap is read; one whose
records do not say, or one that printed it too, leaves it not read.  NT-registered-late: STOP U2 -> END, aipanda081's
03:24:34 selection returned 999 and its call printed the task at 1378, after 28 selections on 9 machines from the turn
(03:16:37) returned 999 with none; this also settles which of 081's two processes took it (C-3's "not told").  The
other cap cases (MT-registered-late, MT-rerefine-late, MT-staged-late) take below the cap and are read as before.
Which rows ranked ahead (their modificationtime) and a label per selection (DB-side) are not read.

*Changed (P100, 2026-11-23, the investigator's u26a MT-throttled-late 1):* where U2 asks a caller by the key alone
and finds no pass, the stop said only "none found, and not ruled out".  For a caller whose ways of keeping the row
print no line with the key, that absence is what a keeping pass looks like.  `Rerun._keeping_exits` reads the map's
`ExitKeeps`: for each call into the mover, the exits ending a turn of a loop holding it that keep the turn from the
call (`TurnKeeps.calls`), each keeping that turn from every print of the caller in the loop naming the key (the map's
hole columns, `TurnKeeps.prints`).  AtlasAnalWatchDog.doForPreStaging's continue at 189 / 191 keep the turn of 187
from release_task_on_hold at 196 and from 195; at 285 / 287, 283's from 292 and 291.  The stop says so (P100); it
rules no call out -- that would need a print of the key on every way to the call, which `TurnKeeps` does not give.
Measured (p100 vs p100z / bc, x32d / x32s): qo1's MT-throttled-late's U2 stop alone changes; the five of the 57 with
this premise do not.  *Changed (P108, the map's BG, a4a508c):* each keeping exit is said with the test of the innermost
`if` holding it and its side (`ExitKeeps.tests`, the last the under): "continue@191 (where 190's `userName in
user_motion_to_keep_throttled and transferType in user_motion_to_keep_throttled[userName]` holds)"; P106's kept
premise says them too.  *Not read:* the values those tests read, which a pass prints only with the user (P107).
Measured (ba3 vs t39 on x39s; q108b vs q108a, qo1's MT-throttled-late on x39d): the two
stops name the four exits' tests; nothing else moves.

*Changed (P113, 2026-11-25, the investigator's u28 MT-throttled-late 2; walk w21; the map's BK-2):* the tests are read
on what the last line naming the key at the move printed (`Rerun._kept_by_the_move_s_values`): doForPreStaging's 195
`action=release_transfer jediTaskID=... for user=...`, in a pass that may have moved the row, at or before the move to
the second and within SLACK.  Its turn's values (the loop targets it prints) are put into an `Env`; an exit of that
turn whose test they settle is said to keep none (189's `transferType not in [...]` for a transfer task) or every turn
of the row's.  A test they do not settle reads a container: the map's `GuardFrom` of it names the puts that fill it
(184's setdefault) and, from `at_prints`, the prints on every way to each put in its turn (173, 176).  Those prints and
the keeping turn's others (192) are asked over the stay by the turn's value the put keys by (`HeldChange.key_text`,
`userName`), the test's other turn values fixed (the type), with P107's `_turn_lines`; a jobs task's container (287,
put at 280) has no print before its put, which is said.  A pass printing none of them for the user and the type did
not put them; that one printing them put them is not read off the map (the turn has no exit between, which the map's
at_prints do not say).  The user is never said.  Premises: the move's line's values are the row's all the stay (the
type is the task's, from its errorDialog, not read in the stay); the put's key and the test's left name are one value
because the test compares them.  Measured on x65 (the map's 10b479f): MT-throttled-late is the one case saying P100;
its stop gains the sentence and one ask (the AtlasAnalWatchDog log by the user over the stay, kept for a records
round), and no other line of it moves.  The per-pass reading waits on that round.
*Changed (P113b, 2026-11-30, the investigator's walk-w41 4, MT-throttled-late; delegated design):* P113 left "that
one printing them put them" unread; the map's `TurnPrints.leads` now says it: a turn printing 176 (`has too large
...`) passes 184's setdefault on every way on, so the container 191's test reads held the turn's values in it.
P107's turn lines over the stay are read for it (`_every_turn_led`): where the lead lines number the start lines
(173, the put's other `before` print) less those after the last lead, and all of those are at the move's second or
later, every turn of the stay before the move printed the lead.  A turn of another loop keeping a call into the
mover is read on the same values where its loops walk what the move's loop does (the map's `LoopTarget.iter`,
`_loop_chain`): 285's `transferType not in ['jobs']` keeps every transfer turn from the call at 292.  Where every
call is so kept, P100's site ends the branch -- the caller took the row in no turn of the stay, its exits keeping
every turn from its calls until the first turn under the limit -- instead of stopping.  Premises: a turn prints its
start before its lead; no line with the key in the window (P100's own); the move's values are the row's all the
stay (P113's).  NT-throttled-late (S3, P106's unread passes) is not reached here: its passes printing the key are
read at S3, and P113 does not run there.
Measured: single runs on tree-QX102D (x102 + b8ec23b + this) against bxm, the two cases saying P107 or P113:
MT-throttled-late STOP -> END; NT-throttled-late unchanged.  On x102: END 53 -> 54, STOP 16 -> 15.
*Changed (P113c, 2026-11-30, the investigator's walk-w41 4, NT-throttled-late; delegated design):* NT-throttled-late
stopped on P106: of doForPreStaging's passes in the stay, 96 print the key (S3 reads them) and 1208 print none, read
only on the premise that a pass holding the row prints the key, which the keeping exits (189 / 191, 285 / 287) make
fail ("kept").  At U2's caller path, where that premise is "kept", the value moved and a moving pass is at hand,
P113's reading is run on the move's values (195's at 03:38:21): where P113b shows every call kept in every turn of
the row's before the move, the premise is shown ("kept-every-turn") and the END over the passes stands, saying it.
`_every_turn_led` now also needs the keeping turn's prints that name no key (192 `user=... release throttled tasks
with ...`, printed before each release of the turn's tasks) to have no line before the move: the caller's mark
records end early on 8 of 9 machines there, while P107's lines are the user's on every machine, all the stay.
Measured: single runs on tree-QX102E (x102 + b6e33b7 + this) against bxm: NT-throttled-late STOP -> END;
MT-throttled-late's END gains the 192 clause.  On x102: END 54 -> 55, STOP 15 -> 14.

*Changed (P99, 2026-11-25, the investigator's NJ-defined-stuck 3; walk w14's W14-b; the map's BC, 6b6fc9e):* a caller
whose marks hold no key of the row stopped here (K55), though a run of it may be marked by what a route through it
hands the read site the mover's key comes from.  `Rerun._caller_by_route_key` reads the map's `RouteKey.runs`: a run
of the caller whose mark key holds what a route hands a read site for the column it picks its rows by -- Activator.run's
run at 65, key 1 `self.dataset.name`, what activator.py:70 hands updateInFilesReturnPandaIDs@1448 for
FileSpec.dispatchDBlock (P14b's route of activateJob's key).  The row's value of the column, its own or its linked
rows' of that class (one of the job's 103 files holds a dispatchDBlock), is what such a run is marked by: the caller's
logs are asked by it over the window, at most ROUTE_KEY_VALUES values.  The stop says so (P99), with the passes found
by it in the window, or none, or the asks kept for a records round.  Not read yet: which of those passes took the row
(its `IDs:` print), and "none in the window" as the caller's absence (judgement 3 on the route key's premises).  The
value is not said.  Measured on x65 (the map's 10b479f; 40 s cases, 17 d cases and the side sets): NJ-defined-stuck,
NJ-assigned-stuck and MJ-defined-stuck, Activator.run asked by their files' dispatchDBlock (1, 2 and 1 ask(s)); the
other eight cases stopping at a caller's K55 do not move (the map names no run of theirs, or the row holds no value).

*Changed (P92b, 2026-11-25, the investigator's u25a / u29 NJ-defined-stuck 4):* process_file_callback, the message
processor's way into activateJobs, has no run of its own (its prints go under its caller's run, keyed by a process id),
so P99 named none and it stopped at K55.  The map holds what the step needs: its 125 call hands
update_input_files_at_sites_and_get_panda_ids@1504 the rows' FileSpec.lfn (`RouteKey`, no runs), and its print at 123
holds that column in a hole (`lfn={filename}`, the hole's `columns`).  Where no run of the caller is named but the
route's last call is the caller's own and a print of it holds the column in a hole (not a listed one), the logs are
asked by the row's values the same way, and the records of that print whose hole holds the value in the window are
counted.  The values, for both forms: linked rows read inside the window (their `as_of` in it) are taken only where
they then held what the site and its route restrict their class's columns to and none they refuse -- the rows the
site would still take while the stay held (`Rerun._route_key_values`); rows read after the window are all taken, their
values in it not known.  Measured on x65 against bbaa1ab (40 s, 17 d and the side sets): NJ-defined-stuck and
MJ-defined-stuck gain process_file_callback's ask by their one input not ready (of 103 files; status unknown, the
site taking defined, pending and unknown inputs), and their Activator.run asks stay (the same file's dispatchDBlock);
NJ-assigned-stuck's Activator.run asks go from 2 to 1 (a ready input's dispatchDBlock refused by the site), and its
process_file_callback still stops at K55 (16 inputs pending, more than ROUTE_KEY_VALUES).  Not read yet: as for P99,
which record took the row, and "none" as the caller's absence.

*Changed (B, 2026-11-30, the 12 STOPs with every hand stage ok, MT-exhausted-stuck 3, the investigator's walk-w39,
delegated design):* U2 stopped on "what made <caller> run on the row" (K55) where no pass of the caller took the row
in the window.  TaskCommandoThread.runImpl calls retryTask_JEDI at 304 on the jediTaskID of self.taskList, a list it
does not select itself.  Now, before that stop, U2 reads where the key it hands the mover comes from
(`_key_sources_closed`).  The mover's writes of the subject take the row by one parameter (the map's KeyFrom
sources), and every way of it through the caller's call (`sources.param_ways`, the way's route holding the call)
must end at a selection's rows.  Here that is TaskCommando's ListWithLock of getTasksToExecCommand_JEDI's rows, @4339
and @4564 (the map's ParameterFrom, FieldFrom and elements; no new map reading).  Each selection must have picked no
row of the key in the window:
- `_site_restricts_the_row_out`: it restricts the row's status (the statuslog's column) to values the row held none
  of then -- @4564 restricts JediTaskSpec.status to the commands' doing states, the row 'exhausted' all the stay;
- `_site_rows_no_waker_wrote`: it takes only rows its wakers write, the table written here alone, every waker's
  runs read, none written for the key then -- A2s's premises (@4339, PRODSYS_COMM's command rows), read without
  ending the branch.
Then the caller ran on no row of the key, and the branch is excluded so.  Not where a way ends elsewhere, goes
through another caller (retryChildTasks_JEDI@5445's way is that caller's), or a selection is not shown to have
picked none.  A premise: a row picked before the window is not handed on in it.
Where U1 forks over the mover's callers and every one is excluded -- so, or otherwise, as retryChildTasks_JEDI is by
P78b -- the fork is the mover's exclusion, as a lone caller's is (U1 walks one caller's passes on without a fork).
Before, it stopped on "a branch that was not excluded", the reading of a fork where one of them did it.  A fork over
other branches, or over two movers' callers, keeps that need.  The mover's parameter is P93's
(`_arm_key_parameters`), which gives none where an arm's key has another source.
Measured: bxm (tree-QX102C = the map's x102 + this) against x2m (x102 + a030d1f), 69 runs,
1 changed: MT-exhausted-stuck STOP -> END (branch 3 excluded at U1, each of retryTask_JEDI's two callers excluded).
END 52 -> 53, STOP 17 -> 16.

### K56. An arm with no guard of its own is read at the call that ran it, by what the call handed its run's mark

A status's arm its run shows ran (H2's positive, K54) with no guard of its own ran because a call of its function's
ran it, and H3 has nothing to read.  U3 reads which call: the arm's run is marked by what that call handed it, not by
the row's key -- updateUnmergedJobs < PandaID=... > is the merge job's, and the unmerged job's key is on one line of
it -- so the caller's run is asked by that value.

- The run's mark (the map's `runs` of the arm's function) gives each hole's value and the expression it prints
  (`job.PandaID`); the map's `call_bindings` give, for each call `called_from` lists (the hop into the function), the
  caller's name handed to that parameter (`job` at archiveJob 1783, `jobSpec` at propagateResultToJEDI 4822).  A
  caller's run marks by that name (`jobSpec.PandaID`) hold the same value; a call handing it no name a mark of the
  caller's prints is not asked, and with none, U3 stops.
- The callers' runs are asked over the arm's run, on its machine.  A caller's run holds the arm's whole where the
  call ran it, and of those the innermost (latest begun) is the call's: archiveJob's run holds propagateResultToJEDI's,
  which holds updateUnmergedJobs's when 4822 called it.  A run cut by the window holds nothing, and U3 stops naming
  how many runs it found.  One run of a caller holding the arm's at two calls of it does not say which, and U3 stops.
- The call ran, so its guard held (K54): the call statement's path condition (`call_statements`, one statement on the
  line) is read as H3 reads an arm's, with where the values it held on were printed in the caller's run, and the
  walk stops there as a status's H3 does.  A call with no guard of its own says its callers made it run, past the
  hop read.
- Not read: which call a value carried through the arm tells.  updateUnmergedJobs:1236 copies the caller's
  job.jobStatus, and 1783 is under `job.jobStatus == "finished"`, so a value other than 'finished' did not come from
  1783 -- with no caller's run read.

*Shows:* "U3 which call ran the arm" with the mark's values, each call's handed name and marks, the run holding the
arm's and the call's guards; or "STOP U3: ..." with code K56.
*Revisit:* when the carried value picks the call; when an arm's early exits are its guards (the map's branch
condition, `pathcond.reachable_when`), which takes killUnusedEventServiceConsumers:986 out of this class.

### K57. A run is at the window only where a record of it lies near, not where its span holds it

H2 placed a run, or a pass of one, at the window where its span held it.  `passes_at` cuts a run at its function's
entry rows, but the records at hand are those the asks returned.  Where they hold no entry row, the run stays whole,
and it spans every pass of its mark between its first and last record.  So it is "at" any time between them.

MT-scouted-late (JediTaskSpec.status 'scouted' -> 'running' at 18:49:05) is the example.  TaskRefiner's run
`< jediTaskID=53199089 >` held only the child task's two "pending until parent task 53199080 is done" lines, at
15:53:23 and 22:35:59.  runImpl:257 was positive on it, beside getTasksToBeFinished_JEDI:1672, which made the write.
The census of every H2 judgement over the querier's sets found 7 verdicts in 4 cases on such runs, 6 kept and 1
positive.  All 7 are separate passes under one mark, with no record within 10 min of the window: reactivatePendingTasks_JEDI's
`< vo=atlas label=... >` with records hours apart, and JobGenerator's `<jediTaskID=... datasetID=...>` over 16 hours.
No excluded verdict was on such a run.

Now `which_ran.at_window` places a run at the window where its span holds it and one of its records lies within
EDGE (`recorded.EDGE`) of it -- the door's part near the window.  Inside EDGE the records at hand are what the asks
searched, so a pass at the window has a record near it unless it printed nothing there.
- `passes_at` keeps a pass only where it is at the window this way.  A run that spans the window with none near is
  said so ("N span(s) it with no record within 10 min of it"), and its candidate is left unexamined.
- The runs H2 gathers at the row's second (`_wrote_at`, `_row_at`), and F1's (`rows_between`) and H7's (`missing`),
  keep the span (`which_ran.spans`).  They decide the question's run, and a question's run is read whole, not cut into
  passes.  With the far runs dropped there, MR-T-53351604-rescueTime's one run left in JediDBProxy.log, the
  `< vo=atlas label=user >` mark's 297 passes, became the question's run and was read as one (rule 20's warning),
  where each candidate had been read on its pass at 13:09:13.  MR-T-53348259-rescueTime is read so already (187
  passes).
- Judgement 3 (`_runs_of`) still reads a mover as run where a run of its spans its window (`which_ran.spans`).
  There, "not at the window" would be absence: a mover could be ruled out, and the window's rest asked.

A pass that prints nothing within EDGE either side of its write -- a slow call between two prints -- is now not at
the window, and its candidate is unexamined there: a positive lost, not a wrong one.

*Shows:* "no pass of the key at ...: ... none of its N pass(es) of F is at the window (N span(s) it with no record
within 10 min of it)".
*Revisit:* where a function's pass is silent for longer than EDGE around a write (the map's reach of a slow call);
when judgement 3's twin is decided; when a question's run is cut into the pass at the window, which lets the runs at
the row's second be gathered by records near it too.

### K58. H2 can read another object's run as the key's run, where the run prints the key in another role

A run is the key's for H2 where a record of it holds the key.  It can be another object's run that prints the key
in another role.  TaskRefiner's child-task run `< jediTaskID=53199089 >` printed the parent's key 53199080 in row
262's `parent_tid` hole, and runImpl:257, which writes the child's `impl.taskSpec.status`, was read on it (MT-scouted-late).
K57 removes that run there, since it was not at the window.  The census found no other case of the class.

A rule would read a run as the key's for an arm only where the key is in a hole that holds the key of the row the arm
writes -- the run's mark, a local, a loop's element, or an SQL bind map.  The map types a hole by the column it holds
(row 262's `parent_tid` as `JediTaskSpec.jediTaskID`), not by which row's key it is.  It names the written row only
for an arm's must prints (`Branch.must_names`, row "written"): for 52 of the 242 positive or kept verdicts of the
census.  257 has no such name, and 616's reading of the mark's `jediTaskID` cannot show it holds the value the write
counts.  On today's map the rule would cut the tie of the other 190, of which 4 are wrong.

*Revisit:* when a case shows another object's run at the window; the map would then be asked to name, for every row
of an arm's function, which holes hold the written row's key.

### K59. A bare mark with a blank is cut by the map's marks of its log, not at its first word

`records.PREFIX` takes the first word for the mark where no bracket ends it.  A LogWrapper prefix or a MsgWrapper
token holding a blank was read short:
- `update_job PandaID={job_id} PID={os.getpid()}` (pilot_api.py:513) was the mark `update_job`: every pilot's call,
  with the key in the message.  U2's mark round (`recorded._read`) asked `update_job` on api_pilot.log over U2's
  window, 5.6 h on two machines each, in MJ-merging-stuck and MJ-transferring-stuck (the harness's round 21 re-run).
  The key's own ask had returned the call whole (Start, executing, Done).
- AtlasAnalWatchDog's ` #ATM #KV doForPreStaging label=user` was `#ATM`, every ATM action's lines (MT-throttled-late,
  7 asks).
The map holds 86 LogWrapper and 16 MsgWrapper runs whose mark has a blank and no bracket.

Now `records.cut_mark` cuts a line again by the map's marks of the runs printing into its log: the marks of the runs a
statement prints through, its own and those handed to it, under the files the map follows its logger to (basis
`logger`), of the builders that write the mark bare (LogWrapper, MsgWrapper).  Where one starts the line and goes past
PREFIX's cut, ending at a blank, it is the mark; the longest wins.  Both readers of a line (`read_log`,
`recorded._record`) call it.
- update_job's run is one call, the key in its mark, so the mark round does not ask it.
- `#ATM`'s is `#ATM #KV doForPreStaging label=user`.  It is still a shared mark, which the mark round asks (below).
- A hole is one word.  A value holding a blank leaves the line as PREFIX cut it.
- A mark with no literal (`{}`, `{} {}`: 283 (mark, log) pairs in the map, the time stamps' empty marks among them)
  is not read: it would cut any word.  make_logger's and create_tagged_logger's marks are bracketed, and PREFIX reads them.

Left:
- A line with no mark at all keeps its first word as the mark: a bare getLogger's `Sent Watcher {id}` in
  copyArchive.log (MJ-sent-late), base_module's `rollback EC:...` in DBProxy.log (MJE-7394762518, MJE-7397173613).
  The map's marks cannot tell such a word from the value of a mark that is a hole alone (DBProxy.log has `{}`).  The
  row that printed the line can.
- The mark round asked a mark the calls share over the whole window: a JEDI worker's `process <host_pid-thread>`
  (MT-scouting-stuck, 5.3 h), `getTasksToExecCommand_JEDI < vo=None label=None >` (MT-passed-late's L2), and
  `#ATM #KV doForPreStaging label=user`.  It asks one near the key's records now (K60).

*Shows:* nothing of its own: the run under the whole mark (`token=update_job PandaID=... PID=...`).
*Revisit:* with the line with no mark; when the map says how each builder prints its mark.

### K60. A mark the calls share is asked only near the key's records, one ask a machine

The mark round (`recorded._read`) asks each mark under which a key record lies, the mark not holding the key, over the
window.  One the calls share returns every call's lines over it: a JEDI worker's `process <host_pid-thread>`
(MT-scouting-stuck, 5.3 h), getTasksToBeProcessed_JEDI's tag on MT-ready-stuck's snapshot (9 asks, 51.4 h).

Now a mark that every map mark of a run printing into the log reading it says the calls share -- none of its holes
holds a column that is a table's identity (`TableRecord.identity_attrs`), and it is no time stamp (`RUN_KEY_TIME`) --
is asked only within 2 EDGE of the key's records under it on its machine, inside the window.  The windows of one
machine are joined where they overlap, one ask each with their marks' strings (`recorded._calls_share`,
`_share_index`, over `records.runs_into`, which K59's `_bare_marks` reads too).  An asker that reads a run at a row's
moment (`whole`) asks as before; so does a mark no map mark reads, and one holding a table's identity.
- Not asking such a mark (a probe, sh1) lost the key's own pass under it: getTasksToExecCommand_JEDI's 13 records at
  09:33 in MT-exhausted-late, and the arms MT-exhausted-stuck and MT-paused-stuck excluded by it came back kept.
- One ask a machine and mark (a probe, sh2) made more asks: MT-ready-stuck 9 -> 34.

Measured as sh3 (this rule on 58db119's files, xxii's T) against mk1 (58db119):
- No verdict, END or stop moves: 144 cases, the 65, attr, MT.  The asks move, with the notes on them, and
  MT-ready-stuck's STOP S1 count (9 -> 10 asks).
- The asks of the key's runs under a mark not holding the key, all sets: 41 over 129.7 h -> 42 over 45.2 h.
  MT-scouting-stuck 5.3 h -> 0.3 h, MT-ready-stuck 51.4 h -> 10.9 h.

Left:
- The rule's premise: a key's run under a shared mark prints its lines within 2 EDGE of the key's records.  A run
  printing them farther apart is read cut.  None in the sets.
- A shared mark whose key records spread over the window is asked over it: MT-throttled-late's
  `#ATM #KV doForPreStaging label=user`, on every machine every few minutes from before the window to after it (7 asks,
  12.2 h).

*Shows:* the note "<n> mark(s) the calls share (the map) asked only within 20 min of the key's records", and the asks'
why "..., near them: a mark the calls share".
*Revisit:* when the map says where a call's run starts and ends, so that an ask is one call's span.

*Changed (2026-11-20, the harness's T check: three S2 asks of updateWorkers "< harvesterID=... pid=... >" over a 5.5 h
stay):* any identity hole made a mark the calls' own, and harvesterID is WorkerSpec's identity, so the mark of every
call one harvester makes through one server process was asked whole for a job's PandaID.  For the question's key
(`RecordedLogs.key_class`, set by the asker), only a hole holding the identity of the key's own class, or of a class
whose rows reference it (`references_to`, moved here from rerun's `referencing`: a task's datasets and jobs), makes a
mark the calls' own; one holding another class's identity names who makes the calls, not the row, and is asked near
the key's records.  Other keys (a linked row's value, ...) keep the old rule.  Measured (p7xm, 49 cases): the 21 it
reaches by the records (all updateWorkers for a job's key) say the mark is shared and read it from a wider record; no
outcome moves.

*Changed (2026-11-20, the harness's rnd14 (a): NJ-merging-stuck's 10-min ask of an updateWorkers mark returned 14245
lines, all that harvester's calls):* near the key's records is still every call of a mark that names another row.  For
the question's key, a mark whose holes name a row of a class neither the key's nor a child of it -- a hole holding its
identity, or a column referencing it (insertNewJob's `<JediTaskID=... idPool=...`, the task's, for a job's key) -- is
not asked: the key's records under it are read as its run, cut at both ends (`_another_rows_marks`, with `_partial`'s).
A reader that finds no write in such a run does not say none was written: A2's wakers (`_waker_writes`, `cut_runs`)
read a waker whose write a row would show, with a run of the key under a mark read so, as not read (C's wakers, whose
writes no row shows, are said as before).  Measured: MJ-transferring-late's S2 ask of updateWorkers' mark went, and its
branch ends (updateWorkers' write shows by no row, C).

### K61. The early exits above a statement are its guards, for every reader

The map's branches say the tests a write runs under with the early exits above it (`pathcond.arm_condition`: an
`if X: return` puts `not (X)` on what follows, `  [at N]` where a name it reads is given a new value between the exit
and the write).  The querier's own readers computed `pathcond.path_condition` from the corpus, the `if`s around a
statement alone, and S3 added `enclosing_guards`' exits to the branches' guards itself, so a guard `X  [at N]` stood
beside its bare twin `X`, which S3 then read in the pass's values.

Now every reader of a statement's guards reads `pathcond.arm_condition`: judge's step 5 and rule 6 (`rewriter`,
`callers_guards`), H2's stand-ins, H3, U3's call guards, S3's exit taken (`blocked`) and the rows it printed on the way
(`_ways_printed`).  An exit's guard is read at its own `if` (`_held_on`, the lines `pathcond.exits_above_at` gives), a
guard `[at N]` only at line N: in a pass's or the rows' values it is not read (`E.read_elsewhere`).  S3 reads the
branches' guards as the map writes them and goes on from an exit's `if` by its line (`early_exit_if`).
- An arm whose only guards are exits has guards now: H3 reads them, as an `if` around it, and goes to U3 only for an
  arm with none.  MJE-7398540916's killUnusedEventServiceConsumers:986 (`not (notToDelete)`, `not (not deletedFlag)`)
  stops at H3, its exits held with nothing printed; before, U3 asked for the run of archiveJob that called it (K56).
- An arm left that "may have" written, whose exits the rows' values do not read, stops for a run that shows it ran,
  as one with an unread `if`: the doGenerate / doGenerateBuild arms of the MR-J attributes (`not (not readStat or
  taskParamMap is None)`, `not (not tmpStat)`), which ended on "it has no guard".  Their one-of answers stand, the arms
  open.  A writer read on its caller's run whose exit is unread may have written: extractCommon:501's `not (workQueue
  is None)` (MR-T resource_type).
- An exit that reads a method the evaluator does not run goes to H4: setupper:1105's `job.isCancelled()`
  (MF-7398155528), which H4 finds no call setting.  (Since K74 it is read as any other term.)

Measured as ex1 (this on codemap-xxiv bf88f71 + K60, dump x13xxivXm) against the same tree without it (xb1):
- No run crashed.  The case outcomes: END 100 -> 100 (one-of 61 -> 63, plain 39 -> 37), U3's K56 stop 5 -> 4, H3's
  one more.  Within the walks one-of arms ended 43 -> 13, open 99 -> 133.
- No verdict of judge moves; adder_gen process_job_report:395, excluded by rule 4 already, gains its exit's test read
  false (the job merging).
- S3's bare twins are gone: MJ-assigned-stuck and MJ-defined-stuck stop at S3, not one step on at S4 from the twin
  `not (len(self.jumbo_jobs) == 0)` read false at the write (its names are as they are at 1966).

Left:
- The ENDs that rested on not seeing an exit now rest on an open arm.  Ending an arm that may have written on its
  unread guards as premises is another rule, for `if`s and exits alike.
- An arm whose guards its run shows held, with nothing printed, stops at H3; U3 would ask on.
- A method an exit reads (`isCancelled()`) is read only once the evaluator runs the map's runnables.

*Shows:* the exits in "guards of f:N: [...]", each read at its own `if` in "held on ..."; S3's "needs [...]" without a
bare twin.
*Revisit:* with the evaluator running the map's runnables; with the rule above for an arm left with unread guards.

### K62. A condition an arm was left resting on is not what it rests on once H3 reads it holding

H2 leaves a writer that prints nothing (K25) as one that may have written, resting on each of its guards the pass's
values do not read (`StandIn.left`: "its condition X not read").  H3 then reads the same guards (`pathcond.arm_condition`)
at the same row, in the values, in a column the rows file holds (K49) or as its run shows it ran (K54).  The premise
stayed: `arms_left` carried H2's premises to the END, and an END with one is a one-of, "it rests on: its condition X
not read", though its own sentence said the guard held.

Now H3 drops, for an arm H2 left, each "its condition X not read" whose guard it reads as holding, by the record's
guard.  The END rests on that reading (a held column's premise is in its sentence, K49).  What H3 does not read stays:
the functions between a call and the arm, the run not showing the line ran, the key named by no line, an older row.  A
guard read false is as before: the next row, or excluded.  A status's arm is not ended at H3, and its premises are not
touched.

Measured as pm1 (this on ex1's tree: codemap-xxiv bf88f71 + K60 + K61, dump x13xxivXm) against ex1:
- No run crashed; asks 78 -> 78, rows_asks 18 -> 18.
- 8 of the 144 cases move, all MR-T attributes of m-cut2 that TaskRefinerBase.extractCommon writes under
  `'<key>' in taskParamMap`, read in task_params (K49): each END loses "it rests on: its condition ... not read" and
  its code one-of.  reqID keeps its older row, walltime its excluded arm.  The 65, the attribute 60 and MT: no file
  moves.
- By question (the 155 the sets hold): answers 23 -> 31, one-of not answers 39 -> 31.

Left: these ENDs, as every extractCommon one, rest on the store a later call makes (K41: registerTaskInOneShot_JEDI).

*Shows:* "it rests on" in an END, and the branches' premises in result.json.

### K63. Another function's print of the question's column is read only where the map holds one object

The rows file names the spellings of a row (`job`, `self.job`), and the querier read a hole any function printed
about the row (`self.job.jobStatus` in the adder) for every statement that spells it (`job.jobStatus` in the task
buffer's `killJob`).  That reads the same row as the same object.  In MJE-7394762518 and MJE-7397173613, `killJob`
(code 60) packs a `JobSpec` of its own from a SELECT (job_complex_module 997-998).  The SELECT read `holding`, and
`killJob` wrote `closed` at 1059: the statuslog's `closed` row has `killJob`'s time and machine.  The adder printed its
own object's `failed` at process_job_report:444, 0.7 s and 1.4 s after `killJob` ran.  H2 read that hole for 1017's
`job.jobStatus != 'failed'` and excluded `killJob`'s five arms, so the writer was not among the 15 left.

Now a statement is read with its function and line (`Env.reading`).  A hole of the question's own column (`--subject`,
`Env.subject`) that another function printed answers it only where the map's records hold one object (`same_object`).
Each side's ways are followed to the places they reach: the name itself, its `GuardFrom` at the line and its
`ParameterFrom`, through the `ParameterFrom` chain.  They hold one object where they share a place.  The adder's
`self.job` handed into `updateJobs`'s `jobs` at adder_gen.py:472 makes 873's print updateJobs's `job`.  `updateJobs`
hands `archiveJob` the `job` it loops over (TaskBuffer.py:667), so 1268's print is updateJobs's `job`.  Where no record
holds one object, the hole is not read, and the rows file's value is read as it would be with no hole.

Only the question's column: the statuslog shows it change at the question's time, so another object's print of it is
not the value at the statement.  Every column would be too narrow (measured as ra1).  In the 65's A, setup_destination
794's `job.prodSourceLabel == 'user'` was read in the adder plugin's print (register_files:778), another process's
object.  Not reading it left tmp_dst_ddm unknown and turned the END into a stop, yet prodSourceLabel does not change in
a job's life.  The rows file cannot tell the columns that change: `held.at_run` leaves every column of a row fetched
after the run unread (all 125 of MJE-7394762518's job).

Measured as ra2 on the 144 cases, the 65, attr and MT: only MJE-7394762518 and MJE-7397173613 move.  Both keep
`killJob`'s five arms (20 left), and both still stop at H2, since nothing reads the row's value before 1059's write.

Not changed:
- a hole the statement's own function printed;
- a hole of another column, or not about a row (rule 6's `self.job_status`);
- a reading of no one statement (`learn`'s kept row facts), or for no question;
- `printed.py`'s own reading.
What one reading did not read stays its own (`Env.shared`): another statement's reasons do not show it.

Limits: an element of one list is read as the list's one object (the map does not say which element a loop is at); a
field of `self` is matched by its file and name.

*Shows:* "unknown: hole of F:N at ... is another object's" among a guard's values.
*Revisit:*
- another column that changes in the window (`jobSubStatus`, the time columns): it needs the writes between the print
  and the read;
- a print after the statement on the same object, with a write between (updateJobs 639's guard read in archiveJob's
  1268 print, after 649-654 may write the column);
- the row's value at a time before a write, from the statuslog, which would let `killJob`:1059 be chosen.



S2 (`which_ran.judge`) reads a row and a site in one loop as possibly printed in different rounds of it
(`rows.share_loop`): a printed row's arms then do not leave the site out, and rule 3 does not order them.  A loop
that no way through its body runs to the end of, each of whose `continue`s comes after a row inside it that the
pass did not print, went round once in that pass (`rows.once_loops`, `which_ran.once_loops_of`).  Its shapes:
- the DB proxy's retry, `for iTry in range(nTry)`, with no "retry: {iTry}" in the run (on pin m: activateJob,
  updateJobStatus, updateJob, retryJob, keepJob, peekJob, peekJobLog, addMetadata, countFilesWithMap; and
  workflow_core's process_step_checking);
- a loop whose body always breaks (`for (clob,) in self.cur: ... break`);
- a loop over objects one of whose rows in the run printed an attribute of the element whose value is the run's mark
  (`which_ran.keyed_loops`; the mark whole, or a `name=value` field of it): the records are of the round on that
  object, resting on the object being once in what the loop goes over (datasetManager's `for job in jobs`, rows
  printing `job.PandaID`: the pass printed 696 and later rows, so it did not take 664's `continue`);
- the loop each turn of which makes the run's mark anew (the map's RunStart.per_turn_of, `which_ran.per_turn_loop`):
  a pass cut at its turns (P30) is one turn, so it goes round that loop once (W12-b part 1, walk w12, 2026-11-23).
  feed_contents_to_tasks' turns of loop 145 in MT-ready-stuck print 765 'unlock task with True', in the else of 733's
  `not runningTask`: runningTask is true, and the arms 746, 750 and 753 under it are shown kept off.  Measured (q6b vs
  q6a, 0a90cc2's x23{s,d}): MT-ready-stuck's S3 says so, its STOP left with 725, 727 and 731 (under 722's
  taskBroken / taskToFinish, read once the map's at_prints lands); NT-running-late's S3 settles `impl is None` false
  by row 154 (END the same); no other run moved.

S2 (`Rerun._which_way`) reads a pass whose candidates left, kept, are all `continue`s or `break`s of loops that hold no
arm (`rows.free_jumps`), even one the judgement chose by elimination, as taking none (`took_none_but`): such a jump
keeps a pass from no arm (datasetManager's 688 and 690, in the loop over a job's files).  One chosen on positive
evidence stays the way the pass went (MT-ready-stuck's 646, row 645 printing only on its path).

S3 (`Rerun.blocked`) also reads the path condition of each row the pass printed outside any other loop
(`Rerun._ways_printed`), beside the exit's.  MJ-defined-late's activateJob row 111, in the else of 70, says
`not (len(res) == 0 or allOK)`; the exit the pass left by (153, `return True`) is reached either way.

What is still read as a loop that may go round:
- a loop that goes round by running off the end of its body: getJobs 2378 (a retry over candidates, which breaks
  when it got one), and the retries of updateInFilesReturnPandaIDs, updateOutFilesReturnPandaIDs and setGUIDs,
  whose handlers end with neither a `continue` nor a `return`;
- a loop over items (`for file in job.Files`), which prints nothing on its way back, unless its rows print the run's
  mark;
- any loop in a run of several calls.  S3 reads no row's path condition in such a run either.

*Shows:* "row N printed and its arms [...] leave L out (the loop at M went round once: its way back prints row(s)
[R], not in the run)"; "settled by the rows the pass printed on the way [N]: {...}".
*Revisit:* a way back that runs off the body's end and still must print (a handler that prints "retry" and ends).

### K64. An arm's guard reads as the row only the names the map's records bind to what the arm writes

The rows file names the spellings of a row (`job`, `self.job`), and every such name in any arm's guard read the row's
values.  The spelling is not the object.  `killEventServiceConsumers` 818 writes `dJob`, a consumer it packs from a
SELECT (787-788), while its guards `pandaID == job.PandaID` and `dJob.jobsetID != job.jobsetID` read `job`, the job it
was handed: another job.  And the object an arm writes was no row where no rows file spells it: `doGenerate`'s
`jobSpec`, a setter's `self`, `killEventServiceConsumers`' `dJob`.

Now the guards of an arm are read in an env for that arm (`Env.for_arm`, from `Env.reading(..., arm=...)` where H2 reads
a candidate at its statement and H3 reads the chosen arm).  Its row names are the ones the map's records bind to the
object the arm writes (`row_names`), under the premise every such reading makes: this arm wrote the question's row.
- The arm's written expression (its `WriteFrom` of role `object`).  A guard name that is the same expression holds the
  row where the bindings that reach the guard's test are the ones that reach the arm (`pathcond.held_at`).  A field of
  `self` is one place in the method.  setupper's `for job in self.jobs + [None]` binds `job` once, so in the iteration
  whose arm ran, its sentinel test reads the row.
- A name with one way, through no call outside the corpus, ending where the written object's way ends, with equal
  steps.  An element step (`[*]`, `[1]`) alone binds nothing: two elements of one list may be two objects.
- A name whose way is the written object's plus a collection the rows file holds (`Files`) and an element: one of
  the collection's rows (`file`).
- An SQL arm, which writes through a statement and has no written object: a name holding the whole row the statement's
  one key source is read off (the same select, no column, no steps).  Only the sources in the statement's own
  function count: a parameter of it, or a select it runs.  The selects its callers filled that parameter from are the
  same object followed up (archiveJob 1851: its `job`, and two callers' selects).  A key with several sources in its
  own function binds no name.
A name the rows file spells and the records do not bind is not read as the row.  The rows file's other rows keep their
spellings.  An arm the map records nothing written for (no `WriteFrom` of role `object`, no `KeyFrom`: the adder
plugin's `self.result.set_fatal()`) has no record to narrow by, and its guards read the spellings.

Rule 6 (`which_ran.rewriter`) solves a guard for the question's column only on an atom the arm's env reads as the row.
It had taken any `x.jobStatus`: at archiveJob 1783, a caller of updateUnmergedJobs, whose arm 1236 writes `umJob`, it
solved `job.jobStatus == 'finished'`, the merge job's.

The same names read the run's prints (`which_ran.other_objects`).  A row printing the key (`PandaID`, `Env.keys`) of a
name bound to the object the arm writes, under the binding that reaches the arm and in the arm's pass (every loop
holding the arm holds the row), shows which object that pass wrote.  Where every record of it in the run holds another
key than the row's, the row printed for other objects only.  It is not in the run for the row (rule 4, where it is a
must row), and every proof of the arm reads the run without it (`Seen.without`): the rows printed only on a path
through the arm, two rows printed in a row around it, and `printed.py`'s P.  updateUnmergedJobs 1236 writes `umJob`,
an unmerged job.  Under the merge job's mark (MJE-7398264739), its 1252 `update unmerged PandaID={umJob.PandaID}`
printed the eleven unmerged jobs' keys and never the merge job's.  Rule 6 had excluded 1236 only by reading the merge
job's `job.jobStatus` as the row's.  Once rule 6 read only the row's names, 1252 made 1236 positive.  1252 is no must
row of 1236 (the calls between may leave), so 1236 is now kept, not excluded.  Read in one proof only, 1252 still
proved it in another: 1179 and 1252 printed in a row around it.  Only the key is compared: another column's value at
the print need not be the rows file's.

Measured on the map's codemap-xxviii b386318 dump against master's querier on it (qb1), as r0b4, on the 144 cases, the
65, attr and MT: 5 of the 144 move, and no END is gained or lost.
- Four cases (MJE-7395049236, 7396077018, 7396725720, 7398394561) lose a reason of archiveJob 1379's exclusion, which
  stays by rule 4.  1379 writes `dJob`, a downstream job packed from a select, and its step 5 had read the parameter
  `job`'s values (the upstream job) as the row's.
- MJE-7398264739: updateUnmergedJobs 1236 goes from excluded, by rule 6's reading of the merge job's status, to kept.
  It stops at H2 as before, with no "may have changed it last" pair: that pair rested on the exclusion.
- The 65, attr and MT: no file moves.

Not changed: a reading for no arm (`printed.py`, the S and U steps, `learn`'s row facts) reads the spellings as before;
a printed hole is keyed by the printing function's spelling, as its run is the key's run.

*Changed (bundle G, G-1, 80a8458):* a bare name whose hole the map's prints name the written class's key column by
(`function_prints`' hole `columns`) is read the same way: AtlasAnalWatchDog's 195 `jediTaskID={taskID}` in
`for taskID in taskIDs` printed other tasks' IDs only, so 196 wrote none of the key's task.
*Changed (G-1 narrowed, 2026-11-18, after T 7292cc2's check):* only where the name is the element a loop holding the
arm binds whole (`which_ran._turn_elements`, `loop_elements`).  The hole's columns say whose key the value is, not that
it is the turn's object: TaskRefiner.runImpl's 262 `pending until parent task {parent_tid} is done` names the parent
task by its jediTaskID in the turn of this task (`for jediTaskID, splitRule, taskStatus, parent_tid in taskList`), and
G-1 had put it out of the key's prints, so MT-rerefine-late's H2 lost runImpl:258's proof on T (the harness's check).

*Shows:* a guard of a name the records do not bind is not read in the row's values ("not read"); "row N printed only
for other values of X.PandaID".
*Revisit:*
- a pass that left between the arm and a print of other objects (1236's calls before 1252) wrote the object only in
  memory: archiveJob(umJob), which stores it, follows the print.  Reading the store stage would exclude 1236 there;
- the task row a job's arm links to by the value it hands on (`taskSpec.jediTaskID`, `WriteFrom` of role `value`):
  bound once the rows file holds the job's task row (R1);
- a name bound only by a builtin's loop (`for i, job in enumerate(jobs)`) whose function binds it more than once:
  its ways stop at the builtin call.

### K65. A status's arm whose value a method it calls returns is read by the map's ways to that value

PostProcessorBase.doBasicPostProcess:77 is `taskSpec.status = self.getFinalTaskStatus(taskSpec, update_error_dialog=True)`.
No `if` encloses it, so H3 stopped there: "has no guard of its own" (the 8 MTE of m-gaps).  The value is decided in the
method.  The map holds a branch at 77 for each of the method's returns, 13 in all, each with the method's tests marked
`  [in getFinalTaskStatus()]`.

H3 now reads these ways (`Rerun._read_ways`, `callee_ways`).  This holds for a status's arm with no guard of its own,
where the map's branches at its line to the observed value hold such a term:
- Each branch to the value is a way.
- Each term is read in the caller's names at the call (`_in_caller`).  A parameter the call hands a path (the map's
  `call_bindings`) reads that path.  Any other name reads nothing: the method's own local, a parameter left to its
  default, a module it imports.
- The row's own column, the question's (`Env.subject`), is read as the statuslog row before the question's held it
  (`_status_before`).  This rests on two things: no write between left no row, and no write of the column in the pass
  came before the call.
- A way where a term reads false is not the one taken.
- One way left, and the run shows the arm ran (H2's positive on its own run): each term the values leave unread held,
  since no other way gives the value.  This is not a premise: were the term false, the value would differ.  It rests
  on the map's branches being every way there is.
- H3 stops as K54's status does (a status does not end at H3).  The stop holds that way's terms; or the ways left and
  what they leave unread; or no way left, though the run shows the arm ran.  The last is a contradiction: a value read,
  or the map's ways, are wrong.

Not read here:
- a spec's method (`taskSpec.is_hpo_workflow()`, `failGoalUnreached()`), which needs the map's runnables read;
- a class constant (`self.failOnZeroOkFile`, which a plugin sets);
- a column the rows file holds as read at another time (K22): `parent_tid` is read only where its value is the key;
- the method's own locals (`nFiles`, `parent_status`).

Measured as inf1 (this on the tree of codemap-xxviii b386318 with K64, dump x13xxviiiQm) against the same without it
(r0b4).  No run crashed; 8 of the 144 cases move, the 8 MTE; the 65, the attribute 60 and MT: no file moves.  Outcome
kind, step, code and the asks do not move: each stays a stop at H3, now on the ways.
- One way left in 3: 53374152 broken and 53417999 aborted (one way each to the value), and 53425234 done.  For done,
  the way through the parent reads false, since parent_tid is the task's own ID; both are read as fetched, the value
  being the key (K22).
- Ways left in 5: failed 3 of 4 twice, finished 2 of 4 and 4 of 4, done 2 of 2.  They need what no value here reads:
  the counts, the parent's status, the plugin, the spec's methods.

*Shows:*
- "STOP H3: <fn>:<line>'s value '<v>' comes from <f>(): the one of its n way(s) to it the values read leave, its run
  showing it ran ('<term>' held on <name> (<source>); '<term>' held, the only way to the value)";
- "... k of its n way(s) to it the values read leave (<terms> | ...)";
- "... each of its n way(s) to it reads a term false (...), though its run shows it ran".

*Revisit:*
- An arm with guards of its own and `[in f()]` terms besides: S3 meets them at TaskRefiner.runImpl, in no case of
  ours.  Read its own guards as H3 does and the terms as here.
- A spec's method on the row as fetched, where the column's changes are not recorded (splitRule's marks): an answer
  per value -- the way under the value as fetched, the other way under the other -- is an answer while they are not.
- Where a status ends: with a term's value read from the rows file (the statuslog row before), that row and its time
  are where the value came from.  The next question is who wrote that row.

### K66. An attribute's one writer left, none dropped by a guard, is the only way to the value: its guards held

Where H2 leaves arms that may have written (K38), each walks on from H3.  Before, an arm whose guards the values did
not read stopped there, open, even when it was the one arm left.  The answer was then "written last by the one arm
left, which the data does not decide", code one-of, not counted as an answer.  JobSpec.diskIO=652 was one: the map
has one writer of the column, doGenerate:1284, and JobGenerator's log names no job, so its guards (readStat, the task
name at 1013, `not usePrePro()` at 1150) were read nowhere.

Now (`Rerun.arms_left`, `WroteBy.only_way`) an attribute's one arm left is the only way to the value when:
- no other writer of the value was dropped by a guard in H2 (`Rerun._dropped_by_guard`): the judge's step 5 or rule 6,
  or a guard read false on a writer that prints nothing (K25).  For a stand-in, the dropped arms are those its caller
  stands in for (`_guard_dropped`).  The arm itself dropped at a newer row is no other way.  Writers dropped by what
  their runs printed or did not print (rule 4, rule 3, no pass of the key at the window) are evidence, not guards;
- the value is no default (`_a_default`): not NULL, not 0.  A row holds NULL with no write, and 0 where a spec stores
  an unset zero attribute (`JobSpec._zeroAttrs`).  The map does not say which columns default to 0, so every 0 is
  taken as one.

Its guards the values leave unread then held: no other way gives the value.  A guard read through a method held too.
A guard read false still decides: the arm did not write at that row, and its next row is read.  Nothing the arm
rested on is open of who wrote it (its run not shown, a condition not read, the functions between a call and it):
the END has no premise and no code.  The older rows it may have written at are said, as before.  This is not
circular (inf-design.md 8): no guard of another writer is read as held to drop it, and the value is observed.

It rests on the map's arms being every way the value reaches the row.  One known way has no arm: the server's API
(`job_api.submit_jobs`) restores a client's JobSpec whole (`JobSpec.load_from_json_serializable` -> `__setstate__`).
Operationally, a job with a jediTaskID is never made that way, only by JEDI's JobGenerator.

Measured as r5a (this on inf1's tree, K65, dump x13xxviiiQm) against inf1.  No run crashed; 14 of the 144 cases and
the 9 attribute cases below move; the 65, MT and the asks: no file moves.
- 17 outputs (13 questions) move from one-of to END with no premise and no code: attribute diskIO, inputFileProject,
  nOutputDataFiles, inputFileType, coreCount, outDiskUnit, transPath, mergeCoreCount and ticketID; in the cases
  diskIO, inputFileProject, nOutputDataFiles, jobMetrics, inputFileType, prodUserID and resource_type twice.
- 6 MR-T cases gain the H2 line only: they end with their guards read (K49), so nothing is held by this.
- transExitCode 0, twice, does not move: 0 is read as a possible default.

*Shows:* "END <subject>='<v>' written last by <fn>:<line> (the one writer of the value left, none dropped by a guard:
no run shows the line ran; its guards held, the only way to the value ('<guard>', ...)[; the others in the rows'
values]), in the pass of ..."; a line "<arm> is the one writer of <subject>=<v> left, none dropped by a guard: the
only way to the value".
*Revisit:*
- A column's default other than NULL and 0, and which columns default to 0: then a 0 the column cannot default to
  (transExitCode) is no default.
- A job without a jediTaskID: the API's restore as an arm of each column it carries.
- A status: it does not end at H3 (K54), so the only way does not answer it there.
- The row the END names first is the newest the arm may have written at (K38), and H2 keeps a row whose host holds
  none of the writer's logs.  diskIO 7390316278's END names 'defined' (aipanda098, a server machine with no
  panda-JobGenerator.log) before 'pending' (aipanda085, JEDI's insert); the statuslog's host is the machine of the
  process that wrote the row, so the row is 'pending'.  Before, the walk stopped at H3 and named no row.  K67 reads
  such a row on the run that recorded it.

### K67. An arm whose logs never name the key is read at a row on the run that recorded the row

H2 scans the statuslog rows an arm's pass can write (K38).  Where no line of the arm's logs holds the key, no run of
it at a row is not its absence (`Rerun._unshown`), so the arm may have written at every such row.
JobGenerator's pass marks its lines `<jediTaskID=... datasetID=...>` and prints no PandaID: on m-cut2 and the
attribute cases, 145 arm x rows of 58 arms were left so.  diskIO 7390316278's one arm, doGenerate:1284, was left at
'defined' (aipanda098, 01:26:11) and 'pending' (aipanda085, 01:26:10).  Its pass records the row later, in
another function: runImpl calls storeJobs at 845, and insertNewJob records the job's status.  The server's
reassignJobs -> resetDefinedJob wrote 'defined', called by JobGenerator's PandaClient.reassign_jobs over HTTP.

Now (`Rerun._recorded`, `_recorder_read`) such an arm is read on the run that recorded the row.  The map's history
pairs on the arm's object, whose call runs after the arm, name the call (`Recorder`: the function, its line) and the
methods that record the row (`HistoryPair.writes`).  Those methods' logs (`files_of`: a DB proxy method's are
panda-DBProxy.log and panda-JediDBProxy.log) are asked on the row's machine for the key over the row less and plus
EDGE, each whole.  Then:
- no run of those methods holds the key there, in their logs read whole there, one of them there at least
  (`Log.without`: a listing says the machine holds no file of the log), each method printing the key before it
  records the row: the arm's pass did not write the row, and the arm goes from it.  Only the host's runs count.  A
  log no recorded list has the host for (`not listed`) comes asked of every machine (K13, `Log.unlisted`).  It is
  not read whole there.  jediTaskID 7391196833's ask of JediDBProxy.log on aipanda092 ('defined', 12:29:43) was
  widened so.  Its 'pending' row is at 12:29:42 on aipanda084, so an answer of every machine may hold
  insertNewJob's run there, which is not 092's.  A method prints the key first
  where, before each of its history writes, a print every path runs (`prints_key_before`, `rows.must_rows`) has a
  hole naming a column the key fills, or every run mark of the function holds one: insertNewJob's "inserted
  {PandaID}" (3199, before its INSERTs, which the bulk path defers to bulk_insert_new_jobs 3713), updateTask_JEDI's
  mark `jediTaskID={}`, prepareTasksToBeFinished_JEDI's and setScoutJobDataToTasks_JEDI's task lines.  A row whose
  recording calls are not all so stays.
- such runs, every one inside the call of a pass of the call's function at the row, on its machine
  (`which_ran.recorded_in_pass`, by `inside_call` and the map's reach, `_called_at`): the arm's pass at the row is
  that one.  It is said in place of the key not being named; whether the arm's line ran in it is not read.  The
  pass is asked by its marks (`_pass_marks`): a hole of the map's mark whose columns name a column the methods' runs'
  marks hold (`mark_columns`: insertNewJob's `<JediTaskID={} ...>` holds `JobSpec.jediTaskID`, runImpl's
  `<jediTaskID={} datasetID={}>` names it).  The first round asks for the value the rows file holds, not read as
  the value at the row (K22); the reading takes it from the methods' runs, which ran at the row.
- else, it stays as it was.  An ask no record answers is kept for the asks file with no stop, the pass's in the same
  round as the methods'.

A writer that prints nothing is read at its caller's call on the way to it (K25, `StandIn`, `Wrote.via`): the
pair's caller and point.  Such an arm is read on that caller's recording calls only (`Recorder.points`).  Another
caller's pass is not its pass: setSplitRule:925, read at AtlasAnalWatchDog's doForTaskBoost:723, is not read on
AtlasProdWatchDog's doActionForReassign pass, which records the same task row by the same method.  Read on every
pair, the arm read at one caller took another caller's pass as its own.  Its row went only where every caller's
calls ran none.

A run read inside a call says only that it ran while the pass was in that call: a log line names no process.  Two
passes of one function on one machine are both its passes, so that does not move the reading; another caller of the
method there, for the same key in the same seconds, would.  insertNewJob is called from storeJobs alone (at 455, and
through bulk_insert_new_jobs at 510), and storeJobs
from JobGenerator, the server's API (no JEDI job) and TaskBuffer 678.  No birth is read (the map reads insertNewJob's
INSERT key as handed in, new_row None): the pass is read by its call, not by the key being new.

A call with no print every path runs after it is placed by the caller's two records in a row around the inner run
(`_between_records`), where a path from the one's print to the other's runs the call and no other print.  Only a
print the run would show closes such a path (`Seen.would_show`: rule 4's test of a missing row, `absence_trusted` and
`would_print`; `which_ran._shown_by`).  runImpl's storeJobs call at 845 sits in a while loop that calls on after it.
Its records around insertNewJob's run are 837 ("submit njobs=16") and 883 ("successfully submitted").  Every path
between them runs 838, `tmpLog.debug(main_stop_watch.get_elapsed_time(...))`, a row whose text the reader cannot
read: its record between the two was read as no row, and the print closed the only path.  So jobsetID 7390861912's
'pending' row on aipanda088 had its pass and insertNewJob's run, and was not read as that pass's.  `rows_around`
(a line shown run by the rows around it, `flow.passes_through`) reads the same two records and takes the same prints.
For a path through the call this can only add a pass; for every path through a line, only take a proof away.

Measured as k67b (this less the two-records reading, on the r5a tree, dump x13xxviiiQm) on the 14 m-cut2 cases'
records of K67's own round, against r5a's tree on the same records; then as k67a5 (with it) against k67b.  No run
crashed.  The 65, MT, m-failed and m-gaps do not move.  The attribute cases read a snapshot of older records, so
K67's asks stay unanswered there and only their window lines and asks move.  15 m-cut2 cases move, and no outcome
kind, step, code or branch count:
- 8 ENDs name 'pending' in place of 'defined' (nucleus, lockedby, prodSeriesLabel, diskIO, jobsetID, jediTaskID,
  processingType, workQueue_ID): the server's 'defined' rows go in all 14 job cases.  diskIO's is K66's END,
  whose first row is now the right one.
- 6 one-ofs drop the 'defined' rows from their branches (hs06, maxCpuCount, maxCpuUnit, maxWalltime, job_label,
  minRamCount), 2-16 "not its row" lines each.
- splitRule 53351604: the task's 'defined' row (its birth, on aipanda089) leaves the TaskCommando and WatchDog arms,
  the stand-ins read at their own callers' calls.  Its one-of stays; the arms name 'running' and 'ready' only.
- The positive is said once, for jobsetID's 3 JobGenerator arms at 'pending', and only with the two-records reading
  (k67a5: 1 of 144 cases moves, its premise kind).  The other 13 job cases ask their insertNewJob mark's records on
  JEDI's host (K13), one ask each.
- K67's 45 first asks are answered and gone.

*Shows:* "  not its row: <arm>[, read at <caller's call>] -- <methods> ran no run of <key> near the row on <machine>
(<logs>, read whole there): no pass through its call that records the row wrote it"; a premise "its pass at the row is <run>: <methods>'s run of
<key> ran inside its call at <site>; whether the line ran in it is not read".
*Revisit:*
- A recording call across processes (JobGenerator's reassign_jobs over HTTP to the server's reassignJobs): no history
  pair crosses it, so the server's 'defined' is read as no row of the arm's pass, not as a row its pass caused.
- A status's question, where the row's writer is the answer ("which run wrote the row"): the same reading.

**K67b B: a record naming the key's digits only as another column makes no run of the key** (`key_holes`, tmaeno's
OK 2026-11-17 22:42).  A record whose message alone holds the key's digits made its mark a mark of the key's run: in
`records.runs_for`, and among the marks `recorded` asks for.  So a child task's `updateTask_JEDI < jediTaskID=<child>
>`, which prints the parent's ID as `:parent_tid` (1483) or `parent_tid=` (233), was asked as a run of the parent
(NR-T-53639338-modificationTime's H2 ask, stopped by the harness in rq2).  Now such a record is read by the map's rows
of its log (whole first, loosened only where none reads it whole).  Where every hole holding the digits names columns
-- a printed bind map's bind by its WritePrint column, any other hole by its `columns` -- and none is the question's
class's identity, it names another column, and makes no mark of the key's run.  This holds for the question's key
only (`Rerun._other_of`, `RecordedLogs.other`); a caller's value, a bare mark and a function's name are read as before.
A record no row reads, a hole naming no column, a WHERE bind no WritePrint writes, or a cut record: the key, as before.
A mark with another record of the key stays a run of it.  The census over the 48 cases (rq2b records, 22:00-22:05)
found 4 kinds dropped, all task questions: getJediFileAttributes 3003/2984 (a job's run printing its files'
jediTaskID), updateDataset 1262/1270/1275 (Panda dataset rows), increaseRamLimitJobJEDI 2668, and child tasks' prints;
job questions dropped none.
*Risk:* a print of another class's column holding the key's value (a file's or dataset's jediTaskID), in a run that
writes the key's row without printing it, would lose that run.  None of the four kinds writes the task's row.

*Changed (P43's redo, 2026-11-18, the investigator's u11 NR-J cloud 1, gshare 1, delegated design):* a row no machine
is known for -- H2's row from a new job's creation to its first status, "on every machine (no row says which run wrote
it)" -- was left as it was: `_recorded` read only a row with a machine.  Now its recording methods' runs of the key
are asked of every machine over the row less and plus EDGE (`_recorder_anywhere`).  Runs on one machine alone make it
the host, and the reading goes on there as above.  None, in logs read whole, each method printing the key first, is
"not its row" as on a host.  Runs on two machines say nothing.  NR-J cloud: JobGenerator's doGenerate arms writing
cloud are recorded by insertNewJob's "inserted <PandaID>" in runImpl's storeJobs; panda-DBProxy.log and
panda-JediDBProxy.log are asked of every machine (2 asks).  NR-J gshare stops at H2 on reassignShare (P40) before.

*Changed (P43's next step, 2026-11-20, the investigator's u15 NR-J cloud 1):* the records answered those asks, and
insertNewJob's run of the new job's PandaID was on 081 alone, but no JobGenerator pass held it inside its call at 845:
insertNewJob prints under `<JediTaskID=N idPool=M>`, which every call for the task shares, and no entry row cuts it,
so the run held calls from 08:31 to 12:06.  Where no entry row cuts such a run at the row, the call at the row is the
span of the records holding the key, where they all lie within EDGE of it (`key_call`): a new row's own key is printed
by the one call that inserted it.  NR-J cloud now names the JobGenerator pass at the row (081, 09:10:16,702 ..
09:10:27,188, insertNewJob's run inside its call at 845) for each of the four arms.  *Not read:* which arm ran.  None of
doGenerate, doGenerateBuild and doGeneratePrePro prints in the pass (doGenerate's rows print with time profiling only),
and their tests read the task's columns (`taskSpec.cloud_as_vo()`, `usePrePro()`, `useBuild()`), whose row the rows
file does not hold (it holds the job's only).  Measured on the 26 of the investigator's 47 that read a row's recorder:
only NR-J cloud moves.

### K68. A local printed before an arm on every path is read by the arm's guards, through a conversion too

H2's step 5 (`which_ran.judge`) reads an arm's guards (`pathcond.arm_condition`) in what the run printed: a column
of the row and an attribute of self for its class (`stable_holes`), and, in U2's passes, a local bound once in the
whole function (rule 17).  A local bound more than once was read nowhere, even where nothing binds it between its
print and the arm.  killJob's chain (1026-1063) tests `code`, a parameter bound again at 853 (`if isinstance(code,
int): code = str(code)`).  840 prints `code=2` (or 4, 10, 51, 60), and all five arms of the chain were kept in the 9
job cases whose run holds killJob.

Now (`which_ran.printed_before`) step 5 also reads a bare local N, printed as `{N}` or `{str(N)}`, where:
- a row of the arm's function prints it before the arm on every path through the arm (`rows.must_rows`), and the run
  places a record of that row (`Seen.unambiguous`).  TaskCommando's runImpl prints `executing {commandStr}` at 133
  and at 235, in two arms, so 235's "executing incexec" is no record of 133; the guard of 181 reads `commandStr` from
  129 instead (`start for {commandStr}`);
- every record the row reads in the run shows one value.  With two calls printing two values, which one ran the arm
  is not known;
- the value shown is the one the arm reads, by the map's reading (`pathcond.held_since`, PVH): no other write of N --
  a binding, a `del`, the function's entry -- reaches the arm past the print, and a value that is not an immutable
  scalar (an object's str, a container) is not changed in place on the way (`changes.object_changes`).  Where only the
  shown value reaches, the text is read as the literal it spells (`put_printed`): `ignore_hard_exhausted=True` is
  True, as every hole is read.  Where a rebinding turns it on its way (a conversion: `code = str(code)` under `if
  isinstance(code, int):`), the type decides which way it took: the text is read as each value it can be (itself, and
  its literal where that prints as the text), each takes the way its tests give, and it is put only when every way
  gives one value -- `code=2` is `"2"` on both, and `code in ['2', '4']` holds.  Under `if flag:` an int 2 may reach
  the arm as 2, so nothing is put.  The conversion's way needs the print to write the value as str() does
  (`trace.renders_as_str`).
A name the reading already holds, or a spelling of a row, is left as it was.

Rule 17 reads a local wherever the function reads it, so only one bound once.  This reads one print and one statement.

Measured as p2a (this without the placed-record rule, on k67a5's tree with 7b5c368's querier, dump x13xxviiiQm)
against k67a5, then as p2b (with it) on what p2a moved.  No run crashed; attr and MT do not move, nor the 65 but Fr2.
19 of the 144 cases and Fr2 (dump and readat rows) move: 21 outputs, 41 arm verdicts from kept to excluded in 13 of
them, and no choice, END or STOP kind:
- the 9 killJob cases: 4 of the 5 chain arms go each, by `code` as text; H2's STOP lists one killJob arm left (MJE
  7383377087: 20 left -> 16, killJob:1028);
- MR-J-7390861912-jobsetID: insertNewJob 3146 and 3151 go (`origEsJob=False` at 3115, the call's one record before
  "inserted 7390861912"), and its one-of names 6 arms, not 8;
- 3 MT passes of getTasksToExecCommand_JEDI lose the avalanche arm 4436 (`commandStr` printed at 4382 in the key's
  iteration, "got 1 tasks"); the pass still goes by 4442;
- 8 outputs only add a step-5 reason to an arm already excluded (updateJobStatus 355, setup_destination 924,
  TaskCommando 181, retryTask_JEDI 5330), and MT-exhausted-late to retryTask_JEDI 5058 too.
p2a read 133's ambiguous record in 3 of them; no verdict moved by it, and p2b reads 129 there.
The move to PVH was measured as p2n against p2o (querier-v 3eb560c, which reads by line span as p2b; dump 5c1172d).
No run crashed, no verdict moves, and attr and MT do not move:
- the 9 killJob cases change the wording of their 36 step-5 reasons only ("as str: code = str(code) at [853]" ->
  "through code = str(code) at 853");
- A-rec and N-rec add a step-5 reason to updateJobStatus 229, already excluded by rule 4.  51 prints
  `status=running`, and the binding at 229 reaches 227 only by a second pass of `for iTry in range(nTry)` after `nTry
  = 1`, which the map's flow reads as one pass; the line span took 229 as a binding on the way.

*Shows:* "step 5: guard \"not (code in ['2', '4'])\" is false ({'code': 'hole of killJob:840 at <span>, through code =
str(code) at 853'})".
*Revisit:*
- A print on some paths to the arm only; a conversion of a conversion (the map reads it as another write); a test of
  a conversion that reads another name (`if flag:`), which the shown values could decide.
- An attribute chain (`self.job.jobStatus`) is PVH's v2, for (iii), J and P1.

*Changed (P50's rest, 2026-11-20, the investigator's u2 NT-assigning-late 5):* AtlasProdTaskBroker's runImpl prints
`{len(nucleusList)} candidates passed data check` at 528, then `if not nucleusList:` at 530 sends the turn to 532's
`continue`; both failed passes printed 0, and S2 left 14 exits open, so S3 stopped on arm 633's guard.
- `printed_before` reads a hole `{len(N)}` of a bare local: the count is put as `len(N)`'s, and, where its caller hands
  `truths`, N's truth (its length not 0) goes there as `evaluate.truth` reads an atom from its `fixed` -- N's value is
  not put, so no comparison of N is read off a count.  The premise: N's class has no `__bool__` of its own.  N, a
  container, must not be changed in place on the way, whatever the count.
- Of the rows printing a name before the statement, only the last is read (each of its records in the run one value):
  `held_since` reads the way from it, so an earlier row shows an earlier value -- 317, 421 and 457 print
  `len(nucleusList)` too, each before a rebinding.  It was every row's records.
- S2 (`_which_way`, `_exit_by_printed`): of the exits a pass that ran no arm may have left by, the one the test of the
  `if` holding it sent the pass to, on those values -- the exit in its body (its `else`), the statements before it
  there falling through or raising out of the turn (a raise from a call caught past the turn's loop does not come
  back to it), and the pass shown to come to the `if` (a row of its own block before it placed in the pass, the
  statements between alike).  Where exactly one exit is so read, the pass left by it, or raised short of it.
- S3 (`_left_on_values`): where every pass's exit is so read and keeps the pass from every arm (the map's
  `ExitKeeps`, over the turn; over the whole call for a `return` or a `raise` only), the branch ends on those tests.
*Not read yet:* runImpl's 528 record is not placed: JobBrokerBase.add_summary_message 155 (`{len(new_unified)}
candidates passed {message}`), which the job broker's dry run inside the turn prints with the task's logger, reads
any text in `message` (`(.*)`), so "0 candidates passed data check" is either's (K42).  Its 49 callers hand literals,
none of them "data check"; reading them as the hole's class is asked of the map.  On a copy of the querier that drops
155 for a record whose message is none of them, NT-assigning-late's branch 1 ends: "every pass (2) of runImpl left
by 532, its test 'not nucleusList' True at 530 ...".  Measured on the 47 against u17's base with c7ede8b in: no
output moves.

### K69. A run holding no record only a function prints is its pass only where a caller's row after its call shows it ran

S2 (a mover's passes) and U2 (a caller's) cut each run of the key at the function's entry row (`rows.passes`).  A run
with no entry row read whole in it was kept whole as one pass, and judge read it: the function's rows absent, its
exits behind them were excluded and the one left was chosen by elimination.  Where the function did not run in it
that reading is wrong.
- MT-assigning-late (U2, the caller runImpl at 204): TaskCheckerThread.runImpl and TaskBrokerThread.runImpl each make
  a `MsgWrapper` per pass, marked by its time; the run <2026-10-29/08:55:23.273195> is TaskBrokerThread's ("start
  TaskBrokerThread 5/5", "brokerage with AtlasProdTaskBroker", "done": 253, 282, 292), read as a pass of
  TaskCheckerThread's that left by 165, so "one exit every pass took" failed.
- MT-prepared-late (S2, doBasicPostProcess): 085's post-processing pass stopped after 104 ("checked duplication with
  0"); 129's call prints 83 in doBasicPostProcess or 131 on a raise, and neither is there.  It was read as going
  through 77, and S3 stopped at "what arm 77 wrote, yet the value stayed".
- MJ-merging-stuck, MJ-transferring-stuck (S2, handle_failed_job): the adder's run prints "status after plugin call
  :job.jobStatus=finished", so finalize_job_status (279) did not call it; it was read as going through 374.
- datasetManager's FinisherThr.run (MJ-assigned-stuck): its runs under the PandaID token are another thread's
  "skip since ... is missing with rule" (963).
- Right, and kept: setup_jumbo_jobs returned at 1967 printing nothing; setupper's run prints 205 "took" and 206
  "end" only after calling it at 202.

Now (`which_ran.passes_of`, for S2 and U2) such a run is the function's pass only where it shows the function ran:
- a record only the function's rows can have printed (`rows.line_writers` names no other writer; "getting Impl" is
  both runImpl's), or
- a record of a caller's row that every way from the caller's entry reaches only through one of its calls of the
  function (`which_ran.called_in`: the map's `Calls.callers`, every call of the caller handed at once to
  `flow.passes_before`, on the tree the calls index walked).
Otherwise it is not shown to be a pass of it, and is set aside: U2 drops the run, and S2 reads the window without it
(its callers' passes where none is left, K55).  A mark naming the function keeps its run, and a run the entry row cuts
is read as before.  Set aside is not shown not to be: a run of the function's that shows neither is lost, and a U2 or
S2 "every pass" is then read over the rest.  The function's own row unread does that too: ContentsFeeder's
"failed to get taskSpec ..." lines, set aside, left Tr's S2 saying "every pass (8) left by 646" while two passes in its
window took 158 -- K70 reads them.

Measured as u69n against u69o (querier-v cac0bf1: bc48751 with the map's b7b2f40; xxix's dump 5c1172d, pin m), every
set: no run crashed; 10 of 144 outputs differ, the 65 and attr do not, MT in one (the same as m-cut2's).
- The four wrong readings go: MT-assigning-late's branch 3 stops at K55 ("setCloudToTasks_JEDI's pass on the row
  inside runImpl's call at 204"); MT-prepared-late, MJ-merging-stuck and MJ-transferring-stuck lose S3's "what arm
  77 / 374 wrote, yet the value stayed", and U2 stops at K55 on the caller's call (post_process_tasks 156,
  process_job_report 446).
- Set aside rightly: datasetManager's 5 runs (MJ-assigned-stuck), the adder's one-line runs of
  `AdderGen.dump_file_report` (the pilot API's, before the window).
- Kept by a caller's row, the wording only: setup_jumbo_jobs x2, setup_source, subscribe_dispatch_data_block,
  check_output_file_metadata x3.  None of their calls is under and/or, if-else, a comprehension or a lambda.
- Wrong: Tr (above, K70); doPreProRefine (MT-scouting-stuck, before the window, no verdict moves; *Revisit*).
With K70 (u70n), the same but Tr.

*Shows:* "...: the run is not split; no record only <fn> prints, nor a caller's row after its call: not shown to be a
pass of it", or "..., its call shown by run:205 after its call(s) at [202]".
*Revisit:*
- A caller's row another class's method prints alike: MT-scouting-stuck's TaskRefiner run (08:41:58, before the
  window) ran doPreProRefine, called by AtlasAnalTaskRefiner.doRefine at 208 before its "done" at 280; AtlasProd's
  doRefine prints "done" too (174) and does not call it, so the run is set aside.  The run names the class, "refining
  with AtlasAnalTaskRefiner" (TaskRefiner 282, the impl `FactoryBase.instantiateImpl` chose by `taskrefine.modConfig`
  for vo, prodSourceLabel and taskType), right before 284 calls `impl.doRefine`: the impl's class rules out a method of
  a sibling class (the map's parts: the receiver held from the print to the call, and the class a method is of).
- A callee's row as the evidence (the function handing its logger down), and a caller two hops up.
- A call the statement may skip (under and/or, if-else, a comprehension, a lambda) counts as passed once the statement
  is entered (the map's finding); a handler after a logger call follows reaching's raise rule (a).
- S2/U2's candidates have no way for a function that runs to its end: check_output_file_metadata (MJ-merging-stuck)
  is read as leaving by 181 while the job was "finished" and it ran through its loop (not K69).

### K70. A line its logger writes with no mark is read from its first word, and is a run of its own

`records.PREFIX` takes a line's first word for its mark where no bracket ends one.  A logger that writes no mark
starts the line with its text, so the text's first word became the mark.  ContentsFeederThread's `self.logger` is the
module's logger (ContentsFeeder.py:36, handed to `WorkerThread`); `feed_contents_to_tasks` wraps it in
`MsgWrapper(self.logger, "<jediTaskID=... gshare=...>")` at 172, only once the task's spec is got.  Where it is not,
157 prints `failed to get taskSpec for jediTaskID=...` with the bare logger and 158 goes on to the next task.  Two
things went wrong with that line:
- the row did not read it: the record is the mark `failed` and the message `to get taskSpec ...`, and the row's
  pattern starts at `failed` (`Row.texts` joined the mark back only for a print starting with a hole, K53);
- every such line of a machine's log -- every task's, over days -- was one run of the mark `failed`: Tr's run on
  aipanda088 held 11292 records, 3 of the key's.
Before K69 that run was a pass of 2 days with nothing read, and S2 stopped on it ("which way pass 1 went").  K69 set it
aside (no record of the function's rows), and Tr's S2 said "every pass (8) left by 646": the key's lines at 07:25:50
(aipanda088) and 07:26:06 (aipanda086), in the window, are passes that took 158.

Now (`records.unmarked`, from the map's rows: a row with no prefix, printing into the log, whose pattern starts with
a literal word -- `records.head_word` -- and reads the line as written from that word on):
- `records.runs_for` makes each such line a run of its own (`Run.alone`); its missing rows say nothing
  (`Run.would_print` is false): nothing in the line says which other lines are of its pass;
- `Row.texts` and `rows.line_writers` read it as written, the mark joined back, for a row with no prefix whose
  pattern's first word is the mark.
A line that starts with the word but does not match the row's pattern stays under that word, as before.  The door still
asks for the "mark" `failed` over the window (`recorded`: the key's records under a mark not holding it), which a new
record round would change; it is not changed here.

*Changed (UMK, 2026-11-13):* the door no longer asks for it.  A key record `records.unmarked` reads as a line its logger
writes with no mark has no mark to ask whole: the other lines starting with its first word are no part of its run.
The ask was not only idle but blocking: unanswered, it kept the whole log from the reader.  copyArchive's module logger
prints `reassignJobs for JEDI at Nq/Nr overshoot site ... ([...])` (633) before its kill at 634; MJE-7398283030's line
(16:34:42,640) was in the record, yet the log was "no log to hand" until a round asked `reassignJobs` on aipanda094.  On
the 8 gaps MJE cases of the r27 records, END 4 -> 6 (7398283030 and 7395160958, by 633's and 860's lines), with no
second-stage ask left of that kind.

Measured with K69 as u70n against u69o and u69n (querier-v cac0bf1 with K69 alone; xxix's dump 5c1172d, pin m), every
set: no run crashed; against u69n, past K69's new wording, only the three outputs holding ContentsFeeder's lines move,
and xi's copy of one.  Tr: the 6 run lines are 11 runs of one line; 07:25:50 and 07:26:06 are passes 9 and 10, 158
chosen by positive evidence (157 prints only on a path through it); branch 2 stops at "S2: one exit every pass took"
(8 passes by 646, 2 by 158).  MT-ready-stuck: 5 runs of one line, all before the window (08:25:50): the passes and stops
do not move.  MT-defined-stuck: 27 runs of one line, none in the window; "pass(es) after the window" goes from 2 to 24.

*Shows:* "token=failed 1 record(s) ... (key on 1; read alone: its logger writes no mark, so the token is the line's
first word...)"; in Tr's S2, "-- pass 9: 2026-10-29 07:25:50,756 .. ..., 1 record(s); printed {'jediTaskID': 53343550}"
chosen 158 by positive evidence.
*Revisit:* the dump holds 630 such rows (60 logs, 334 log-and-word pairs); a line of one word, with no blank, is not
read (it holds no key, so it makes no run of the key).

### K71. A guard reading the question's column the pass filled from the row reads the statuslog's state before the pass

Judge's step 5 reads an arm's guards in the pass's values.  The question's own column (`<job>.jobStatus`) was not
among them where a guard reads it from the row the function fetched: the rows file holds it at another time
(`Env.unread`, K22), and no print of the pass shows it.  killJob reads `job.jobStatus != "failed"` at 1017 after
`job.pack(res[0])` at 998, `res` the rows of 992's `SELECT ... WHERE PandaID=:PandaID`; J (H2's step 3) needs it to
read the chain 1017 .. 1072 down to the arm the pass took.

Now (`which_ran.row_state`, after K68's `printed_before`): a chain a test reaching the arm reads (`pathcond.tests_on`
on the map's tree), spelling the question's row and column (`Env.subject`), is put with the statuslog row in force
when the pass began (`which_ran.state_before`), where the map says every write of it reaching the read
(`fills.row_fills`) fills it from one row -- `fetchone`'s, or the rows' element at a constant index -- of a statement
testing a key column equal to a bind, as the subject's column, with no call changing it in place on the way.  Any
other write reaching the read -- a store (killJob's 1028 .. 1063 before 1071), a parameter, a binding not from a row
-- leaves the chain unput for the arm; a value a print showed is kept.  The state: the last statuslog row before the
pass's first record; none where a row of another machine falls within the pass's span (the read may come after it).
A row within the span written by the pass's own machine is its own write, after its read (A-rec's updateJobStatus
prints "old=starting new=running", the statuslog holding running at 10:14:50.111 from aipanda092 inside the pass
10:14:50,068 .. ,077, starting at 10:14:39.53 before it).  A pass's stamps are the database's clock within a second on
the server's machines (`which_ran.CLOCK`: their statuslog rows fell inside their runs to the second, bamboo-e1) and
within the windows' slack on JEDI's (`Log.jedi`, from the records' services).

Premises: every change of the column leaves a statuslog row (the current PanDA version); a key column tested equal
reads the question's row.
Narrowed from the design: a local filled from a select item (updateJobStatus's `oldJobStatus`, unpacked from 119's
row at 123) is not read -- the map's parts do not say which table the item is of, and another table keyed by the same
column holds a column of the same name (JEDI's datasets' `status` by `jediTaskID`).

Measured as u71n against u70n (querier-v cc8903d: ac31839 with the map's ede4a1d; xxix's dump 5c1172d, pin m), every
set: no run crashed, and no output moves, as predicted -- alone it chooses no stop (it is J's premise), and no guard
it feeds reads false in a pass.  In MJE-7383377087, run in-process with `row_state` wrapped, killJob's arms 1028,
1047, 1053, 1059 and 1063 are handed `job.jobStatus` = 'merging', the statuslog row before the pass (aipanda095,
2026-11-02 15:14:55); 1017's `job.jobStatus != "failed"` holds.  The time is the same (+2 %).

*Shows:* "step 5: guard 'job.jobStatus != ...' is false ({'job.jobStatus': "the statuslog row before the pass, '...'
at ..."})" where the state makes a guard false; nothing where it holds.
*Revisit:* the select item's table (a part to ask the map), and a value filled in another function (the adder's
`self.job`, filled in `run()` at 111 and read in `process_job_report` at 415: the map's next part).

### K72. A kept arm binding a local to the observed value is positive where a row of its pass printed the local with it and only it gives it (P1)

H2's step 6.  P reads no run where a row inside a loop printed more than once.  A batched pass left an arm kept that
its turn's own row shows ran: `prepareTasksToBeFinished_JEDI` goes round seven tasks from 3852 in MT-running-late, and
the question's task's turn printed "done new status=prepared" at 4074; 4061 `newTaskStatus = "prepared"` was kept.

Now (`which_ran.printed_local`, after P is read again with the other verdicts, on the kept arms): an arm binding a
local T to a constant equal to the observed value is positive where a row R of its function printed T (or `str(T)`)
with that value in one placed record of the pass, and only it can have given it:
- the pass: in the key's turn of the innermost `for` around R -- from the record of the loop's turn start
  (`which_ran.turn_start`: of R's must rows before it, the first whose innermost loop is that one) whose hole of the
  loop's target holds the question's key (`Env.keys`), to that row's next record -- or, R in no loop, a run that is
  one call (`Seen.single_call`);
- Q: the latest placed record before R in the turn or call from which every way to R binds T (`flow.runs_after`, T's
  bindings and the turn start as stops).  With none, R in no loop, the call's entry, where no way from it reaches R
  with T unbound (`pathcond.held_at`);
- the givers: of the bindings that can be what R reads (`reaching.reaching`), the ones run after Q within the turn
  (`flow.runs_after` from Q, the turn start a stop) that can give the shown value -- a constant equal to it, or a value
  no constant spells.  P1 holds where they are the arm alone.

Q, not the loop's head: the map's reaching reads no path's condition.  3852 does not bind `newTaskStatus` again at its
head, and the ways skipping 3906's and 4015's bodies, open only when `toSkip` is True, reach 4074 unbound.  From 4025,
the latest record of the turn, every way binds it (4028's and 4051's if/else), and of 4030, 4053 and 4061 only 4061
gives 'prepared'.  A turn that printed no row after 3907 says nothing.

Premises: a turn's records follow one another in the run (one thread goes round the loop); the map's reaching may give
a binding that cannot reach R, never leaves out one that can; T's hole is read right (`rows._regex` splits two holes with
no text between them wrongly -- 4074's `jediTaskID` and the conditional after it -- and 4074's T is apart from both).

Measured as u77n against u76n (querier-v 7ea1de8 with the change; xxix's dump 5c1172d, pin m), every set: no run
crashed.  MT-running-late and MT-scouting-late in m-cut2 move as predicted: 4061 and 3966 are positive by P1 (Q at 4025
and at 3956), chosen by positive evidence, and the walk goes on from H2 through L2 to U2, where it stops on both callers
(K55).  Nothing else moves.  Against the prediction, the MT set's runs of the same two questions do not move: there H2
stops asking a log its records lack, and no run is read.  The time is not compared (5 jobs, beside the map's builds).

*Shows:* "P1: row R printed T='v' in the turn of jediTaskID=<key> (row S at <span>), at <span>; every way from row Q
(at <span>) to it binds T, and of the bindings run since ([...]) only A gives 'v'".
*Revisit:* an attribute's arm (MT-ready-late 905 twice, `taskSpec.status`; MT-aborting-late 197,
`tmpTaskSpec.status`): an attribute changes inside a call, and another function's arm may write the same value -- it
needs the map's reach from the calls between Q and R, and rule R's breaks and keeps in place of the bindings.  A run
not readable as one call, R in no loop (MT-toincexec-late 5334: `retryTask_JEDI`'s rows printed several times): a
reading splitting a run into calls.

*Changed (P35 (c), 2026-11-19, the investigator's u12 NT-finishing-late 1, delegated design):* the arm may bind an
attribute of a local (`tmpTaskSpec.status = JediTaskSpec.commandStatusMap()[commandStr]["done"]`) and a value no
constant spells: the row shows what was bound (TaskCommando's 200, `set task_status={tmpTaskSpec.status}` through
`tmpMsg`).  An attribute's bindings are its own assignments and every binding of the local it hangs on.  A record
two rows of the function find alike (200's and 323's `set task_status=...`) is the row's where the last record before
it only one row finds is a print from which the row, and none of the others, can run with no print between
(`_record_of_row`).  Of the bindings that can give the shown value, one under a guard the pass's printed values make
false gives nothing (`_guard_false`: 181's `not (commandStr != 'reassign')` with commandStr printed 'finish'), and so
does a binding of the local to a new object of a corpus class whose constructor binds the attribute only to other
literals (`_constructed_other`, the map's FieldFrom in `__init__`: 154's `JediTaskSpec()`, status None or 0).
NT-finishing-late: 197 is positive, H2 chooses it, the walk goes on past H2.

### K73. A kept arm is positive where its call ran the head if, entered no handler around it, and every test down to it holds (J)

H2's step 3.  An arm left kept by P and P1 under a chain of ifs whose tests the run's values decide had nothing to
show it ran.  killJob's cancelled arm at 1072 under 1017 and 1071 (MJE-7397556704): the call printed 840 "code=50",
942 and 1145 "com=True kill=True time=0", and no row prints only through 1072.  14 H2 stops of m-gaps and m-cut2
were so, each with one killJob arm kept beside unexamined candidates (and, in two, beside kept arms of other functions
none of whose rows the run printed).

Now (`which_ran.ran_down_to`, after P1 on the kept verdicts, where an env is handed), in a run that is one call
(`Seen.single_call`) with no traceback of the function:
- *the head* H: of the ifs holding the arm, outermost first, the first the call is shown to have run, with no loop,
  handler or `match` between it and the arm (`_head_ran`).  A placed row from which, or from an earlier placed record
  (or the call's entry), every way passes H (`flow.runs_after`, H a stop); or a row printing a local whose shown value,
  of the bindings run since a record from which every way to the row binds it, only bindings behind H can give (P1's
  givers, `reaching.reaching`).  killJob: 1145's `flagKilled=True`; of 875 (False) and 1098 (True) only 1098 gives
  it, and every way from 840 to 1098 passes 1017;
- *no raise between*: a try whose body holds H has a catch-all handler, and the call entered none of the handlers of
  the tries holding H or inside it before the arm.  A handler is read as not entered where the map says every way
  through it passes one of its own prints (`HandlerMark.prints_on_every_way`, HPC) and none of them is in the run,
  each where the run would show it (rule 4's reading).  A marking call's prints are not read: 1161 calls `_rollback`,
  which writes to `self._log_stream` with no key, and `dump_error_message`, whose 319 prints a traceback the reader
  cannot read; its own 1170 (`time=...`) is on every way;
- *the tests from H down* (`pathcond.guards(arm, f, head=H)`, H's own included, an early exit's on the way it stays)
  hold, each read at its own if: the values printed before it (`printed_before`), a name its print shows as several
  values read under each and taken where all give one answer (`_truth`: killJob's `code=None` is None or "None", and
  `code in ['2', '4']` is false under both), and the question's column the pass filled from the row (K71's state
  before the pass), also where other writes reach the read: each must be this function's, reached with no call
  crossed, under a test those values make false (`_filled_at`).  1071's `job.jobStatus != "closed"` is reached by the
  stores of 'closed' at 1028 .. 1063, under `code in ['2', '4']`, `code == '51'`, '55', '60' and '10', all false with
  "50": 'merging' holds.

Premises: the map's flow reads every way a raise may take (`raised` not handed); a handler entered leaves by one of
its exits, not by a raise inside it (the map's every way: a `dump_error_message` that raised would leave 1161
without 1170); rule 4's reading of a missing row; K68's values of a print; K71's premises.

Measured as j1j against j1m (querier-v df23a01, codemap-xxxii merged, with J and without; the map's dump 0a82bd3, pin m,
the same live records) on the cases behind the base's 102 outputs holding a kept verdict (m-failed 8, m-cut2 39,
m-gaps 31, MT 4; the 65 and attr whole): no run crashed.  13 move as predicted: killJob's arm is positive by J and
chosen by positive evidence -- 1028, 1047, 1059 (code=60, beside 13 kept arms of archiveJob and others), 1063 and 1072
(three with code=None, read as None and as "None") -- and the walk goes on from H2 to H4 (11: "3 classes define
_commit") or to L2 (MJ-pending-late, MJ-starting-late: two asks of logs the records lack).  MJE-7396802500 stays at H2.
Nothing else moves; the 65's and attr/MT's outputs are equal.  The time is not compared.

*Shows:* "J: the call ran H (row R at <span> printed T='v', which of the bindings run since row Q (at <span>) only
[...] can give, every way to them passing H); it entered none of the handlers [...] around H..A (their own prints not
in the run); the tests from H down to A hold: '<test>' True ({...}) ...".
*Revisit:* a run of several calls (MJE-7396802500: killJob's two calls at 05:27:04 and 05:40:46 stay one run, 840
not cut, K47) -- a reading splitting a run into calls, or the map's capture of 840; the key's turn of a loop (P1's
turn) as the unit; a handler covered only with its marking calls (the DB proxy retry idiom: `retry : {iTry}` on the
way that continues).

### K74. A guard's call is read as any other term; H4 (which call set it) is retired

H4 took a guard reading through a method with no arguments whose value the values left unknown, found the one class
in the corpus defining the method (census.py, by name, the test modules too), the methods assigning what it reads on
`self` and the calls of them on objects held as `self.<holder> = CLASS()`, and judged those calls.  It was built for
`AdderResult.is_succeeded` at adder_gen 440 (case A, October).  Since then only two methods reached it, both with 0
sites: `self._commit()` (killJob 888 in 11 m-gaps walks; it returns the database's answer to the commit, which no
call sets, and the map's Runnable says `database` at base_module 194) and `job.isCancelled()` (setupper 1105,
MF-7398155528; a function of `self.jobStatus`, which is assigned directly, not by a method).  A guard reads through
three kinds of call: a state its mutator calls set, a function of the object's fields, or an action's result.  H4
read the first alone, and the first is the second with the field's writers.

Now (stage 1a of out/gm/gm-design.md, tmaeno "OK" 11-10): H3 reads a call in a guard as any term.  Where the run
shows the arm ran, it held (K54's G), for an attribute and a status alike; a status's arm goes on to the values its
guards held on.  census.py, `SetBy`, `Rerun.set_by` and H3's `through()` are gone, and so is the record `_guard_at`
handed H4.  outbound.py lists the corpus by the map's rule (`calls.is_test_module`); census.py had read the test
modules as well, so `_commit` was "3 classes" for two stand-ins in pandaserver/workflow/tests.  The call's value is
to be read by the map's Runnable (stage 1b, in place of evaluate.PURE), and where a status's guard values came from by
S (stage 2).

*Shows:* no step leads to H5 (`Raised`) and the chain after it (H6-H10, R1-R5): they wait for S's end at an
exception (on pin m 53 junction arms write inside an except handler, and 307 have a guard whose name is bound inside
one).  The 12 live walks H4 stopped stop at H3's values held on.  An attribute's arm shown to run whose guard reads
through a call ends at H3 (none in the live sets).
*Revisit:* at stage 2's exception end; if it does not enter H5, remove H5-R5 then.

### K75. A change on a term's way is chosen by its run (S4c) on four premises the walk does not read

S4c (the analyzer handover's out/gm/gm5-design.md, tmaeno "OK" 11-10) reads the changes the map says may be made to a
term's value between where its way ends and the read: it keeps those that change what the test takes off the value
(scope 2), drops a store whose literal is not what the run printed (V) and a change whose calls or statement the run
shows did not run (H2), and reads the one left as an arm.  Case A's `self.add_result` goes to `set_fatal` at
adder_atlas_plugin 789 and stops at `is_fatal`, bound in the handlers at 756 and 763 (S3).  Four premises are not read:

- *What a method reads of its receiver is the map's Runnable `reads`*, and those are the definition's own statements'
  (runnable.py `_Judge.of`), not those of the definitions it calls.  On pin m 38 of 102 runnable records would read
  more (the map's RTC census); 28 of them (`JediTaskSpec.useBuild` and 19 more through `check_split_rule`,
  `JobSpec.isScoutJob` and 7 more through `check_special_handling`) read `[]` today, so a test calling one on a term
  takes nothing off it and every change of the term is dropped as not read.  No live walk reads a term through one of
  the 38 (gm4p's 273 files).
- *A change chosen by elimination made the printed value*, not the way's end.  Since Q7 (out/gm/qk-design.md) what an
  object a class made held of the part at its start is read where the map holds the field's FieldFrom
  (`sources.part_start`: the class's `__init__` binding's literal), and the change ends the part only where that start
  differs from the print; elsewhere the way stops naming it.  Case A's `AdderResult.status_code` has no FieldFrom in
  x13fgtBm (only the class constants rc_*): the map makes one only for a field step after an object's or self's end,
  and the test reads status_code through `is_succeeded()` (asked of the map, 2026-11-11).  A change only kept is chosen
  only where V matched its stored literal to a print.
- *A local bound to two constants in two arms ends* where its ways do.  Since Q7's (f), a literal that would turn the
  test its run held false is dropped (`parse_result < 2` held: not 2; `not status`; ktn: 4 terms in 22 lines), which
  tells them apart where the test is the term's alone; where the test does not tell (another name unknown), both stay.
  register_files' `is_failed` (False at 743, True at 759) is K's to tell (its handler), no longer this premise's.
- *The if that tells apart the constants one call hands a parameter* (S2's (a), `Rerun._split`) is read by the map's
  GuardFrom at its test, and the map makes none for a test that guards only a binding: add_main 127, which tells
  `ignoreTmpError`'s False (130) from its True (134), stops at no-record.

An arm read on no run (an attribute's, with no window) is not read by S4c: its changes stay on the way, named.
*Shows:* where one of the first three fails, a change dropped or chosen, or a term ended, wrongly; where the last
does, a stop at the if's test (no-record).
*Revisit:* the first on the map's RTC (callees' reads carried); the second when the map answers the FieldFrom ask (a
field a method the test calls on an end reads); the third where a test that does not tell meets a walk; the last on
its SBG (a GuardFrom for a test on the way to a source's binding).

### K47. A candidate is read on its function's pass that holds the key at the window, not on a run that spans it

H2 (`which_ran.judge`) read a candidate on whichever run of the key in its log spanned the window, and took the one
with the most rows proven (`run_holding`).  A mark that names no key spans every pass of a worker.
rescueUnLockedTasksWithPicked_JEDI's `< vo=atlas label=user >` run on aipanda081 held 155 passes, with the key in
one at 19:11.  It was read for the write at 13:09:14 that aipanda082's pass made.  A run found alone was taken as it
was, another method's included (insertNewJob read on updateWorkers').  On m-cut2, 11 of 93 choices were such runs
(the analyzer handover's out/wr2).

Now `which_ran.passes_at` reads the runs that span the window in four steps:
- it drops a run whose mark names another method (`of_mover`, S1's rule);
- it cuts a run into the function's passes at the records the map reads as its entry row whole (`rows.entries`,
  `trace.reads_whole`: the row's mark, then its message, anchored at both ends), the records before the first a pass
  of their own.  The row's pattern is searched, and `start` finds a loop's `start 3/10 jediTaskID=...`
  (prepareTasksToBeFinished_JEDI:3854, getTasksToExecCommand_JEDI:4346) and a callee's `start taskType=anal` through
  the same logger (doRefine under TaskRefiner's runImpl).  Cut there, the pass at the window lacked the rows before
  it, and rule 4 excluded runImpl:211 (MR-T-53351389-transUses).  The querier's own patterns, read whole, lost real
  entries: Fm's map pattern for TaskCommando runImpl:129 `start for {commandStr}` drops the trailing hole, and a
  LogWrapper's `<setup_destination> ` mark stands inside the message.  A record the map cannot read whole -- its row
  has no capture, or its logger is not bound in the function -- does not cut: the passes it may begin stay one, and
  the word on the cut counts them.  The rule-20 warning and S2's passes of a mover read the same entries;
- it keeps a pass whose span holds the window and that has a record within EDGE of it (`at_window`, K57);
- of these it keeps one that holds the key: in one of its records, or in a run of the key inside one of its calls
  (`inside_call`, with a callee the map's rows say printed that run's key records:
  reactivatePendingTasks_JEDI's `< vo=atlas ... >` pass, inside which release_task_on_hold's
  `< jediTaskID=... >` ran).

A candidate with none left is unexamined, with what each run lacked.  With the list complete and one candidate left,
the judge chooses it by elimination even when it is unexamined, but only in a window that holds the write itself
(`windows.Asking.holds_write`): the value is the time its writer ran (`value_now`).  A statuslog row asked is a
guess at when the value was written, and with no pass there the next row is asked, as before.
MR-T-53354352-actionTime had stood only because its one candidate was read as kept on insertTaskParamsPanda's run.
An attribute's END then names no run; a status, or the move of a late value, stops for want of the pass.

S2 (`Rerun.passes`, which way each pass of a mover went) reads a pass by the same test (`which_ran.holds_key`).
A mover's run of the key under a mark with no key is a poller's whole day.  On m-cut2 S2 had read
getTasksToExecCommand_JEDI's 1149 passes in MT-scouting-stuck, none of them holding the key; 234 with 1 holding it in
MT-exhausted-stuck, 188 with 1 in MT-paused-stuck, and 258 with none in Tr.  A pass of prepareTasksToBeFinished_JEDI
there was read positive at 3994 and 4095 on the lines of tasks 49758808 and 53354973.  The passes without the key are
counted and not read; with none left S2 stops for a pass that holds it.

What stays:
- A log line names no process.  A run inside the pass's call may be a concurrent thread's in the same seconds, as
  for `inside_call` everywhere.
- A function with no entry row is read whole, and so are the passes of one whose entry the map cannot read whole.
- An entry the map reads as not whole where it is does not cut.  The map's capture reads a hole up to the first
  character of the literal after it, so a value holding that character fails: killJob:840's `user=([^\ ]*)\ wg=`
  against a DN with blanks (MJ-pending-late; one pass either way there).  In the xviii dump 3169 of the 7662 capture
  hole groups stop at a blank.  The map's to decide (told 2026-11-01, w1e).
- The prefix proof of a record below MIN_PROOF (`Seen`, K44) still reads the row's own patterns whole, not the map's.
- A pass that prints no record of the key may still have taken the row without printing it.  Whether every way that
  takes the row prints the key is the map's (K19's must_names_whole); until it is read, "not among the rows it took"
  is not said.
- A pass that holds the key is read whole, the other rows' turns of its loop included (getTasksToExecCommand_JEDI
  goes round the tasks it selected).  Reading the key's turn alone needs the loop over the rows and its body's first
  row, the shared flow part S1: for H2 and S2 together, after S1.
- The question's run (`_question_run`, one run of one log at the window) is still taken by its span.  On m-cut2 no
  such run is off the window (out/wr1).

*Shows:* "no pass of the key at (...): <run>: another method's mark; <run>: none of its N pass(es) of f is at the
window; <run>: its pass at the window holds no record of the key, nor a run of it inside a call"; and "no run: no pass
of f at T shows it ran".  In S2: "N pass(es) of f in the window print no record of the key, nor run it inside a call:
not read", and "STOP S2: a pass of f in the window that holds the key: none of its N there prints it".  On the cut:
"cut at entry row L of f: N pass(es)", or "entry row L of f is read whole at none of its N record(s) in the run (M
the map cannot read whole): the run is not split" -- whether the map can read the row whole is the row's, so M is N
or the parenthesis is not there.
*Revisit:* a function with no entry row whose runs span hours, or whose entry the map cannot read whole; the
question's run of a mark with no key; the prefix proof (K44) on the map's whole reading.

*Changed (P62, the investigator's u8 W11, 2026-11-18):* in a window at a time column's own value -- one holding the
write (`W.Asking.holds_write`), or a statuslog row within SLACK of the value -- a line writing its clock plus a settled
offset beyond SLACK (the map's `Branch.amount`, `_written_offset`) writes the window's time plus the offset, not the
value, and is out before the judge (`Rerun._offset_out`, in `_selected_out` and `_row_at`), as P42 reads an unplaced
arm.  kickChildTasks_JEDI's `CURRENT_DATE-1` (the child tasks' modificationTime) was chosen at
NR-T-53655760-modificationTime's 'done' 04:37:31; it is out, with updateTask_JEDI 1441's `timeNow - 1 h` and the -6 h
and -1 day writers, and the answer is one of 2 arms the data does not decide (updateTask_JEDI 1443, open;
prepareTasksToBeFinished_JEDI 3839 at 04:37:30, ended).

*Changed (P94's second part, 2026-11-24, found by P94's first measure):* the other side of P62 -- a window at a
statuslog row far from the value.  H2's tries asked a placed arm writing its clock at every statuslog row its pass
can write, so a pass at another time could be chosen for the value: MJ-assigned-stuck's asked walk of
prodDBUpdateTime 13:45:31 (P94) chose insertNewJob 3053 at its birth row 08:32, its write a copy of 3050's
`naive_utcnow()` -- the same walk said the birth no candidate (K29) and P58 said the clock -- where lockJobsForActivator
941 stamps it.  Two causes, one rule (a clock write pins its pass): `_written_offset` read an `attr_time.Arm` by its own
fields, which hold no copy (K-1b's `_copied_offset` reads the map's branch by its identity), so a copied clock went
unread in Q3 -- the arm now carries its `branch`, read for it; and a placed arm whose write is its clock plus a settled
offset is asked only at its statuslog rows within SLACK of when it ran for the value (the value less the offset), or,
where that takes it off every row it was on, around then on every machine (Q3), as an unplaced one is
(`_attribute_tries`' `pinned`; one on no row before is read as it was).  The rows taken off are still read from the
records alone, never asked, for what they show of a log naming the key's runs (`_named`).  The first try of this rule
moved NR-T-53653480-lockedTime's END to one of 2 (runImpl:947 "may have" at 01:05:15): it also asked again, around the
value, arms on no row before (twice, beside F3's near window), and it left the rows taken off out of `_named`; both are
undone, and the END is the one before.  And at the judge, where the tries do not reach (Q2's life of the placed writers,
F3's runs): P62's offset reading, which took a line out only at a window at the value's own time, now reads every row
the scan reads (`_row_at`, `_offset_out` with the window) -- a line writing its clock plus an offset wrote the value
only in a pass at the value less the offset, so at a window whose time is further than SLACK from that it did not
write it; at the value's own time this is P62's reading, said as before.  NJ-defined-stuck's asked walk of
modificationTime 10:03:55, its rows far, went on to Q2's life and chose activateJob 43 (`naive_utcnow()`) at its run at
22:00:15 the day before.  NT-pending-stuck's asked walk of modificationTime 09:32:39 asked 80 statuslog rows from 07:25
on for such arms.
Measured (x48, tree-QP94D): the 15 asked-mode runs and NR-J-7423807701-cloud on the rr1 rows keep their outcomes; three
move lines (NR-T-53639338-modificationTime, NR-T-53653480-lockedTime, NR-T-53655760-modificationTime: the pin's and Q3's
lines).  P94's asked walks: NT-pending-stuck's 80 asks to none, NJ-assigned-stuck's and NJ-defined-stuck's 3 to 1.

*Changed (P25, the investigator's u4 NR-T-53646395-assessmentTime 1, 2026-11-22):* where H2 leaves an attribute's
writer no run shows ran, the line before the END names the selection its key came from (the map's KeyFrom of kind
rows, as `_selection_false` reads it), one of how many the function holds, and reads its condition entry by entry
on the row at the write's time (`_key_selection_held`, `_tree_held`): held, false, or not read, each with its terms.
prepareTasksToBeFinished_JEDI's 3744 keys on @3741 (sqlEA), one of its 7 selections; at 02:06:38 the statuslog has
the task running.  A column of the rows file is read only as `_held` takes it: the rows file's value at the read, not
at 02:06:38, so walltimeUnit, lockedBy and assessmentTime stay not read there, and the entry they are in with them.
`_truth` says false only (true decides nothing there); this reader says what holds too, for the words alone -- no
writer is put in or out by it.

*Changed (P25, the take, the investigator's u23 NR-T-53646395-assessmentTime 1, 2026-11-22):* where every writer of
the attribute writes the time it runs (H2's value-now window) and H3 ends on the writer by elimination, the value is
the second that arm wrote, and its pass then is read as F-4 reads a stay's take (`_value_take`, the one-take reading
`_take_by_row_value` now shared with `_row_value_takes`): by the function's marks' heads around that second on every
machine its log is on, asked where the records lack it, with what it did not print (`_unprinted_take`) on the
object's status then and the function's selections as the map's statement readings (`strategy._statement_reading`).
The print's names the rows file cannot give at the take (K22: a statuslog row between) are read from the selection
the pass took the row by where it holds with one value alone (`_forced_by_selection`): sqlEA took a running task, so
its 'status=:scouting OR (status=:running AND walltimeUnit IS NULL)' says walltimeUnit was NULL.  The END stays the
elimination's; the take and the unprinted print are said before it.

*Changed (P58, the investigator's u4 NR-J-7424719827-prodUserName 2, 2026-11-22; the map's P58, codemap 751cbfc):*
where H2's END names an attribute's writer, a line before it says what the arm's value is made of
(`_value_inputs`): each input its expression reads (the map's WriteFrom of role `input`; a role `value` record only
where it keeps a change), the calls it goes through, and where it came from -- the store of that attribute in the
function before the write (a change of kind `store` keyed by the input's first step) and the store's value, or the
input as it came in -- each parameter read up its ways to their ends (`sources.param_ways`, grouped by end in
`_ends_said`).  insertNewJob's 3082: job.prodUserID through CoreUtils.clean_user_id, stored at 3079 from the
parameter user, which comes from getTasksToBeProcessed_JEDI@3457's rows on three JobGenerator ways, and from the
API's ways besides (a constant, a call, an object, a spread).  Which way this job came by is not read (a JEDI job's
are the JobGenerator ones; the API ways are listed as the map has them), nor what getTasksToBeProcessed_JEDI put in
the task's userName (the hand's DN from the users table).

*Changed (P58's value line, 2026-11-23):* a role `value` record kept for its change said "its value reads
CoreUtils.clean_user_id(job.prodUserID): CoreUtils.clean_user_id(job.prodUserID) was set at 3079", naming the whole
call as what 3079 set; 3079 set job.prodUserID.  A store is now said of the source's path (`job` and `.prodUserID`),
and a value record's source an input record of the same arm reads is said by that input alone, with the calls it goes
through.  Measured (q6g vs q6b, x23s, the 9 runs with P58 lines): NR-J-7424719827-prodUserName loses that line, END
the same; the 8 others are unchanged.

*Changed (P106, 2026-11-23, the harness on NT-throttled-late; the investigator's u27-ntl step 2):* a pass with no
record of the key is read as one for other rows (above) on a premise that was not said nor checked: that a pass
holding the row prints the key.  Both places that leave such passes unread (U2 on a caller's passes, S2 on a mover's)
now read it from the map (`_holding_prints_key`).  *Kept*: an ExitKeeps exit keeps the turn holding the call (or the
arm) from every print of the turn naming the key (P100's ways): doForPreStaging's continue at 189 / 191 -- the
branch's END over the passes read is a stop (P106), its 1208 passes left unread said.  *Shown*: the anchor's
innermost `for` loop prints a line naming the key on every way the map says ends its turns (P75's `_turn_printed`),
or, outside a loop, every way to it prints one (a must row); the END stands and says the premise.  An exit the map
places between the select whose rows the loop walks and the loop (the read site's row loops), keeping the run from
those prints, is named where it is a raise ("unless it raised at 4347 (its error lines not checked)": the commit
after getTasksToExecCommand_JEDI's 4343) and leaves the premise unshown otherwise.  *Unshown*: neither -- a stop.  It
is read only where passes with the key are left to read after the move's own; where none are, the readers that end
the branch (A2's wakers, a lock, a hop, a count turning) say why no pass took the row over the whole window, and S2's
"no pass with the key in the stay" exclusion takes the same premise (said where shown, a stop otherwise).  *Not read:*
the unread passes' error lines, which would show whether one raised at such an exit.  Measured (p106b vs tb3, x33s /
x33d, the 14 of the 57 holding the not-read line): NT-throttled-late's END is a stop (kept); NT-tobroken-late's
branch 2 END and NT-breaking- / NT-passed- / NT-toabort-late's excluded branch 5 say the premise (shown, unless it
raised at 4347); the 9 others change only the not-read line (6 shown, 3 unshown, each in a branch that stops).

*Changed (P106's cover, 2026-11-23, the harness on P107's first form):* "its other 1208 there" was read as the passes
of the whole stay.  The passes counted are those the records U2 (or S2) read hold, and on NT-throttled-late those of 8
of the 9 machines end at 18:06-18:10, the stay at 03:38.  The not-read line now says so where a machine's last pass
ends more than `SLACK` before the window's end (`_passes_cover`, passes-records-end): "(those its records hold, which
end before 03:38:21 on 8 of the 9 machines, the earliest at 18:06:16)".  It does not say why they end there (a daemon
that stopped running the function, or records cut); P107 reads the turn's lines past them.  Measured: among the 57
(p107 / p107d), NT-throttled-late's line alone gains it: in the others the counted passes run on to the window's end
on every machine.

### K50. A row before the site implies it only where nothing on its way to the site may leave

`rows.implying_rows` reads a row before the site as proof only where nothing on its way to the site can leave: no
call but a logger's and no jump (`may_divert`).  An attribute or a subscript that raises is not counted, as it is
not anywhere in the rule.  The row is at the top of the site's block, or nested in an earlier statement it falls
out of (`rows._falls_out`, MF-7397944082 and MF-7396944927, the harness's finding, 2026-11-02): handle_failed_job
prints 370 ("job_failure_postprocessing is back") last in a `try` of an `if`, and 374 follows that `if`.  363
("AdderGen.run will call job_failure_postprocessing") does not: the call after it may leave.  Of q1's 108 kept
candidates, 5 gain such a row (out/ra/d2_kept.out); on r1 374 is positive in 4 m-failed walks and no other moves.  In
MF-7397695467 and MF-7398402231 it is positive next to parse_job_output_report:919, and H2 chooses neither ("2
positive"): both wrote "failed", 374 later in the pass (process_job_report 421, then finalize_job_status at 446).
On q1 919 was chosen alone with 374 kept and the walks went on to H4.  None falls out of a loop's body (it goes back
to the loop), of a `finally` (a raise may be passing through), of a `with` (its exit is a call) or of a `match` (not
read).

*Shows:* "row(s) [..] print only on a path through it" with the nested row.
*Revisit:* when the rule reads the map's flow (`flow.passes_through`'s ways, a raise anywhere) rather than its own.
H2 now orders one pass's candidates by the flow (K51): 374 is a stay in all four walks.

### K51. Of one pass's writes the last that changed the value is the answer, and one that kept it is a stay

`changed.last_change` (rule R) reads the candidates H2 leaves in one pass: those of the question's run, and of the
runs inside a call it made.  The value the pass writes is the one it assigned last, so the answer is the last write
that changed it.  A write of the value already there is a stay, as the census reads a row written again with its own
value (the harness's reading of adder_gen at the pin, 2026-11-03).

- *The order.*  One function of the pass, the anchor, holds the others or calls on into them (the map's reach,
  `Rerun._called_at`), and its rows read as one call.  A run inside a call sits at that call.  Two places are in
  order where the flow runs one after the other and never the reverse.  Any pair out of order, and R says nothing.
- *A call, and a write inside one* (P4, 2026-11-09).
  - A candidate at a statement of the anchor (or of a method of its class, for a chain of self) that runs a call is
    one of the pass's writes too (R1): `process_job_report:446 self.finalize_job_status()`, an arm by the map's
    reading.  It sits at its own statement.  What the call writes is not read, only the value before it, so it is a
    stay or left, never a write of another value.  What the call runs before the write it stands for is not read
    either, as the frames between the anchor and handle_failed_job are not: a call that sets another value and then
    the observed one changed it, and R1 reads it as a stay.  finalize_job_status writes jobStatus once on each way.
    A `raise` writes through the handler it leaves for, and is none.
  - A write inside a call reads the value before it in its own frame first (R2).  That is a hole of the chain it
    assigns at a row every way to it prints first (`rows.must_rows`), printed once in its run, so by the call that ran
    the write.  It is carried to the write as above, past a statement that could change it where the run shows it did
    not run: a must row of it is missing, its absence trusted at a level the run prints (rule 4's reading).  Else, as
    before, the value at the call.
  - A stay read this way, from the rows alone, is out before the order is read (R3); the order is read between the
    rest.  archiveJob:1668 and updateUnmergedJobs:1236 both sit at the call at 472 with no order between them, and
    1668's stay no longer silences R.
- *The value before a write.*  It is read from a printed hole of the chain the write assigns, at a row before it, or
  from the constant an earlier write that ran assigned.  Either counts only where nothing on the way binds the chain
  or hands what holds it to a call that can change it, by P's reading of a call (`printed.self_effects`).
  - The way runs through the rest of the source's function, the anchor between the two places, and the write's own
    function before it.
  - The frames between the anchor and a function reached through others are not read (finalize_job_status, between
    process_job_report and handle_failed_job).
  - *What keeps it on the way* (CK, 2026-11-03).  An assignment of the value's own constant to the chain keeps it.  So
    does a call P reads as able to change it, where two things hold.  First, the call cannot bind what holds the chain
    anew: for a chain of self, `self_effects` binds none of its prefixes; else the chain is the field of a name the
    call is handed.  Second, the map's reach from that call alone (`Rerun._keeps`, a copy of the row as
    `_called_at` asks) reaches no arm assigning the field another value in memory (`reach.moving_off_in_memory`,
    births left out), and leaves no hole; holes closed by their name are counted and said.  This rests on the reach's
    premises, and on the junctions as every assignment of the field by its name.  A write by a name made at run time
    is none: `JobSpec.pack`'s `object.__setattr__`; 421's closure holds one, peekJob's, on a JobSpec it makes.
- *The value a write assigns.*  Its constant, or a printed hole of the expression it assigns, unbound between.
- *The answer.*
  - A write with the observed value before it is a stay, and one assigning another value is no write of it: both are
    excluded.
  - Read from the last back, each write left may be the last change, down to one that ran with another value before
    it.
  - One left that ran is chosen ("the last change in the pass").  More are named, and none is chosen ("N may have
    changed it last in the pass: ...").

In the adder's pass, row 444 prints `job.jobStatus=failed jobStatus=failed` before finalize in the 4 m-failed adder
walks.  So handle_failed_job:374 is a stay: nothing on the way into it binds `self.job.jobStatus`, and its one call
is handed `self.taskBuffer`, `self.job.PandaID` and `self.job.attemptNr`.  The change itself is not read.  Between
416 and 444 the pass calls parse_job_output_report (421) and execute_plugin (425).  P's reading of a call reads both
as changing `self.job.jobStatus`: 820, 885, 919 and 959 bind it, and 425 hands `self.job` to the plugin.  Since the
map's RB (codemap-xx e0f6fce placed the `.get` calls at extract_executor_metadata:710 and update_outputs:393), the
reach from each reaches no arm assigning jobStatus another value than 'failed' in memory: 421 closes one call by its
name (DBProxyPool.getProxy:79 `proxy.wakeUp`), 425 eight (update_outputs' appends on dict elements).  So in
MF-7397695467 and MF-7398402231, 919's 'failed' carries to 441 (959 sets it 'failed' again; the calls at 895, 910
and 425 keep it), 441 is a stay, and the walks name 1813, 919 and 416.  In MF-7396944927 and MF-7397944082, 416 and
441 are both kept and no value reaches 441 (no row before it prints the status), so 1813, 441 and 416 stay named.
1813, archiveJob's UPDATE after the archive, assigns a statement's bind, so no value before it is read.  In the 65's
A-rec, K-rec and N-rec, 444 prints `jobStatus=finished`: 416 assigns 'finished' and is no write of 'failed', and 441
is the last change, as before (416's 'finished' does not carry: 421 reaches parse_job_output_report's 'failed' arms).

The Watcher's pass: run:117 sets `job.jobStatus = "failed"`, and archiveJob:1813 runs inside the call at 135.  P's
reading counts `EventServiceUtils.isEventServiceJob(job)` (129) and `getEventStat(job.jediTaskID, ...)` (130) between
them as calls handed the job, and the reach from each assigns jobStatus nothing in memory (130 closes one call by its
name).  So 1813 is a stay and 117 the last change: MF-7397938541 stops at H3 on 117's guard, MJ-sent-late at L2
(m-cut) and S2 (m-cut2), as before R.  updateJobs:654 assigns the job handed on in another class: it is not read as
the same object, and R leaves it as H2 did.

Measured (rr1 against r1, map x13xixB14m, out/s/s-predictions.txt), every prediction held:
- outcomes: MF-7396944927 and MF-7397944082 H3 -> H2; MF-7397938541 H3 -> H2; MJ-sent-late L2 (m-cut) and S2 (m-cut2)
  -> H2;
- text only: MF-7397695467 and MF-7398402231 (H2 as before), and 32 of the 65's runs (416 excluded, "the last change
  in the pass");
- attr and MT: the same.

With CK (ck1 against rb2, map x13xxB3m read with codemap-xx 5ccd571, out/ck/ck1-predictions.txt), every prediction
held: MF-7397938541 H2 -> H3, MJ-sent-late H2 -> L2 (m-cut) and H2 -> S2 (m-cut2); MF-7397695467 and MF-7398402231
"4 may" -> "3 may" (441 a stay); everything else the same, the 65, attr and MT included.

With P4, in the adder's pass of MJE-7398471285 ('finished'), row 444 prints `job.jobStatus=finished` right before
446, so 446 is a stay.  archiveJob's 1268 prints `start status=finished`; between it and 1668 only 1495
`job.jobStatus = "failed"` can change it (the calls on the way kept by the map's reach), and its must row 1494 "set
jobStatus=failed due to inconsistent input" is not in the run.  So 1668 is a stay, and 416 is the last change.  In
MJE-7398264739, 446 and 1668 are stays the same way, and 1236 and 416 are named: 1236 writes `umJob`, another job
the SELECT filled, which R does not tell from the question's (K58).

With P4 (u76n against u74n, dump 5c1172d, out/h2wcr/u76-predictions.txt), every prediction held: MJE-7398471285 H2 ->
H3 (416 chosen, its guards all held), MJE-7398264739 "2 positive" -> "2 may have changed it last in the pass: 1236,
416"; everything else the same, the 65, attr and MT included.

*Shows:* "rule R: a stay, ... already held ... before it (...)", "rule R: it assigns ... no write of ...", and the
choice's "the last change in the pass" or "N may have changed it last in the pass: ...".  A way kept by CK adds "but to
'<value>' again at <file:line>" and "the calls at <file:line>, ... reach no assignment of <field> but '<value>' (the
map's reach, N call(s) closed by their name)".  A stay read in a write's own frame says "... before it in its own
frame (...)", a statement passed as not run "not run: <file:line> (must row(s) [...] not in the run)", and a call's
stay "what the call runs before its write not read".
*Revisit:*
- with the status at the pass's start (the statuslog's row before the question's, under the premise that no status
  change went unlogged): 416's guard is then read, and the adder's MF-7396944927 and MF-7397944082, where no value
  reaches 441, may move;
- when a write through a statement's binds (1813) is read for the row's value before it;
- when the frames between a join's call and the write inside it are read: in the Watcher's pass, updateJobs (between
  run's call at 135 and archiveJob) assigns jobStatus in memory at 649, 652 and 654 for a jumbo job, and the stay of
  1813 rests on that frame unread;
- when the map gives a write by a name made at run time (`JobSpec.pack`) as an arm, or says which object it writes;
- with the identity of the object a write inside a call writes (K58): 1236's `umJob` is then out of the pass's
  writes;
- when the way from a call R1 reads to the write it stands for is read (the map's arm behind the call): a call that
  can write the field twice on one way is then no stay;
- the carry passes a statement the run shows did not run only in a write's own frame (R2); the anchor's frame and the
  way across frames do not yet.

*Changed (P71, 2026-11-20, the harness's T check, NR-T-53639338-stateChangeTime):* across passes, two positive arms
of a time column left H2 without a choice ("2 positive"): updateTask_JEDI 1467, whose print showed
`:stateChangeTime='2026-11-13 15:29:16'`, and prepareTasksToBeFinished_JEDI 3840, which writes CURRENT_DATE in a pass
from 15:28:26 to 15:29:40.  Where one positive is shown writing the observed value by a print (`Verdict.shown`: P35's
bind map, P1's printed local) and every other writes the clock (`attr_time.NOW`), the shown one is chosen
(`shown_over_clock`): a clock write after it would have left its own second.  An other whose run holds the value's
second is said to have been last only where its write fell within that second; one whose run does not hold it, not at
all -- kept on the chosen arm (`Verdict.clock_others`) and said as the END's premise (`_clock_premise`).  A clock with
an offset, a copy, or two shown arms keep "N positive".  NR-T-53639338-stateChangeTime: STOP H2 -> END by
updateTask_JEDI 1467, 3840 last only within 15:29:16 (its run 15:28:26 .. 15:29:40).

### K52. A writer that writes its loop's objects after the loop is read on its latest run before the row

H2 (`_wrote_at`), its scan (`_row_at`) and F1 read a candidate on the key's runs at the row's second.  A batched
writer assigns each object in a loop and writes them all by one call after it, so its run of the key ends before the
row's second.  datasetManager's FinisherThr.run prints "<PandaID> Finisher : Kill" (730) and sets the job failed
(735) in the loop at 662, then calls updateJobs (761).  In MF-7392812614 the run ended at 13:40:29, and the row was
written at 13:40:42.  So the candidate had "no run of the key" and stayed unexamined.

- *A batched writer* (`rerun.batched`) is one where the map's KeyFrom of the candidate's function says the object
  assigned at its line is handed to a call (`KEY_HANDED`), and a loop of the function holds the line and not the call.
- *Its run* (`Rerun._batched`) is the key's latest run in its logs between the row before and the row's second.  It
  counts only where the records hold it and the log was searched with no hole.  It is handed to the judge as the
  candidate's run, and judged as any run is.  It rests on no other pass of the writer printing the key between.
  FinisherThr runs in a pool of 3, and another thread's pass that printed nothing of the key is not seen.
- *None held*: the candidate stays as it was, and the walk says so.  Nothing is asked: the records' answers search
  each log's whole current file, so in m-failed only MF-7392812614's setupper writers lack the span (2 days back to
  10-31).  An ask back to the row before would stop that walk before H2 judges (tmaeno, W1a', 2026-11-03).

Measured (dw2 against tk1, map x13xxB3m read with codemap-xx 5ccd571, out/d3/dw2-predictions.txt), every
prediction held.  MF-7392812614 goes from STOP H2 to STOP H3: run:735 is handed its run, is positive by row 730, and
is chosen by positive evidence.  H3 then stops on its guards (`not (nTokens <= nOkTokens)`, `endTime < timeOut`), whose
values 707 and 727 print but H3 does not read yet.  Text only: a line per batched candidate held no run, in the other
6 m-failed, MJ-sent-late (m-cut, m-cut2) and the 65's A-db, A-rec, K-db, K-rec, N-rec with their rounds.  attr and MT
are the same.  The run is read only with K53: without it, 735's rows found nothing in it.

*Shows:* "<func>:<line> writes in a batch (assigned in the loop at N, handed on to <call> at M): its run is the key's
latest from the row before (...) to ..., ... in <log>, the log searched with no hole; it rests on ...", or "...: no
run of the key held from the row before (...) to ...; not asked".
*Revisit:* where H2 cannot choose without a batched writer's run that is not held: then ask back to the row before,
by the writer's mark where it has one.

*Changed (P37b, 2026-11-30, the investigator's walk-w38 (a), NR-J gshare, delegated design):* a write saved by a
statement the function stores to run later is not a batch (no loop hands it on), and a birth has no row before, so
neither K52's reading nor its "no run held" applies.  P37 read insertNewJob's pass (13:49:42,715 .. 42,818) as ended
before NR-J gshare's row at 13:49:43 and said "the map has its history call after its write, and no pass of it is at
the row".  The DB truncates, and the row was written by bulk_insert_new_jobs at 13:49:43.84, which runs the
statements insertNewJob stored (3202 into extracted_sqls['job'], the map's RowSave.deferred / run_by, as P87a reads
them).  Now a candidate P37 reads whose write is so stored (`_stored_save`) says "ROW STORED: ... its statement is
stored and run by <runner>, so the row is that run's time, not the pass's".  The runner's run at the row is asked
once per runner (`_stored_runs`): its mark with the rows file's values for the columns the map ties its holes to
(`bulk_insert_new_jobs <jediTaskID=...>`), in the logs the pass was found in (the statement runs in the process that
stored it), every machine, the row's second less 1 s to 2 s after.  Said: found, with its first record; none; or not
in the records, the ask kept, stopping nothing.  A premise: the runner's run after the pass on its machine ran what
the pass stored.  The pass stays the candidate's run, as before.
Measured: p37m (tree-QX101I = the map's x101 + this, before asking only in the pass's logs) against q2m
(02d4b3c), 69 runs, 4 changed, no END or STOP line moved.  NR-J gshare, prodUserName and VO say "ROW STORED" for
insertNewJob's pass and ask bulk_insert_new_jobs's run at the row once each (panda-JediDBProxy.log, every machine,
3 s): asks 2 -> 3, 0 -> 1, 1 -> 2.  NR-J cloud, where no pass was found before the row, asked the runner in both of
its logs (13 -> 15); asked only in the pass's logs now, it is as before (p37d-unjcoud: asks 13).  END 50, STOP 19.

## The walks (`asked.py`)

### K32. The walks read the code alone, not the instance record the map was built with

The querier's walks (`asked.walk`: the map's `trace.Asker` over `asked._types()`; under `ROWS_FROM=walk` the rows'
skeleton too) read the corpus with `Types(ROOTS, {})`: a module name holds what the code says.  The map built the
dump with an instance's record (`MapFragment.instance_record`, `calls.read_recorded`), which the dump names by its
path and digest only.  On x13vi1k the record is ATLAS production's `g_pluginMap`, empty, so `panda_config.getPlugin`
returns None at its three callers (adder_gen 174, setupper 109, closer 126) and the ATLAS plugin class is taken; the
walks read getPlugin's `type[Any] | None`, so the plugin constructor's binding names every plugin class of the name
and says the call may land somewhere the reading cannot name, where the dump's reach has the ATLAS one.  The walks
name more, never less: the steps and the questions are the same.  By the mover tables no S4 walk starts in those
files -- the census's movers there have no arm (AdderAtlasPlugin's process_subscriptions, register_files and
update_outputs, Closer.run, of FileSpec.type) -- and the 307 guards S4 walks from in 75 movers' functions read the
same with the record and without, as do two rounds of every question from their arms (out/ir/ir-predictions.txt,
ir1 and ir2, 2026-10-29).  The steps that read the plugins otherwise -- H1 to H6, F1, S1's reach -- read the dump.
Not measured: R2's and value_diff's walks, which start where a case's traceback or diff is, past two rounds.

*Shows:* silent that the record is not read; where a stop line prints the binding (S4, R2, value_diff), its "returns
from ..." names every plugin class and "the call may also land somewhere this reading cannot name".
*Revisit:* when the census gives a mover in a plugin's file an arm, the record holds more than `g_pluginMap`, or a
case's answer rests on such a binding: the map would put the record's values in the dump, and `asked._types()` would
hand them to `Types`.

### K76. A pass whose calls recorded the row at an edge of the value's time moved it there, and the edges compare to the microsecond

S2 (and U2) read a mover's passes in the value's time: a stuck value's window, a late value's stay, judgement 4's
passes before the move, a mover L2 follows (K15).  The window kept every pass whose last record fell in or after the
second the time opened, by the mover's own log alone.  So it read as one of the value's time the pass that wrote it:
MT-passed-late's TaskCommando pass (23:53:06.836 .. 08.976) set `tmpTaskSpec.status` to 'passed' and called
updateTask_JEDI at 201, whose run in JediDBProxy.log (08.967 .. 08.976) recorded the statuslog row 23:53:08.970163; S2
stopped on which way that pass went, and the case lost its END.  The second kept a pass over 0.08 s before the row
(MT-scouted-late's setScoutJobData_JEDI) and two begun 4 and 6 ms after the move (MT-exhausted-late's runImpl and
retryTask_JEDI).  In the hm2 measure 16 live cases read such a pass (the analyzer handover's out/gm/hm2-predictions.txt).

Now (`Rerun._stay_edges`, the analyzer handover's out/gm/qk-design.md "BP'", tmaeno "OK" 2026-11-13):
- the time opens at the value's statuslog row the window's start names (the one --since names, else the last of that
  second) and ends at the next row; a row with its time_extended is compared to the microsecond: a pass over before
  it, or begun after the move, is not read, and said;
- a pass whose calls recorded the row at an edge is the pass the value moved in, or moved on in, and is not read as
  one of its time: the run of a method that records the row, near the row on the row's host, inside a call of a pass
  of the function the map's history pair names after one of the mover's arms (K67's `_recorder_read`), the mover's
  pass being that one or inside it (`Rerun._recording_pass`).  A method's run under its own mark holds every call of
  it (updateTask_JEDI's 21 records over 15 hours): it is cut at its entry rows to the call at the row, for H2's K67
  reading too.  Where the pass's prints cannot bracket the call (TaskCommando's "done with" after it is printed by
  rows 202, 217 and 232 alike), the call is placed inside the pass's own first and last records, the history pair
  saying it records the row after the arm; either way the call was running at the row's time, from its first record
  to the pass's next record after it (updateJob's call at 'transferring', 08:25:56.779 .. 56.863, the row 56.844,
  printing nothing after its UPDATE).  The asks for the caller's pass are then not kept.  Judgement 4 takes the one
  that recorded the move as the pass that moved it on, where the records show it; else, as before, the passes ending
  at the move's second or later;
- a row that writes the value again over the same value is no edge (MJ-defined-late's activateJob, 'defined' over
  'defined' at 08:28:36.007): its pass is read, the reason the value stayed;
- a history pair whose write is the mover's own call (level 0: getTasksToExecCommand_JEDI's
  `self.record_task_status_change(jediTaskID)` at 4508, updateJobStatus's `self.recordStatusChange(...)` at 484) is
  read on the function that call enters, the one the map's reach goes into from that line (`Rerun._own_call`), with
  the mover's pass in hand (`Rerun._own_call_pass`, out/gm/qk-design.md "BP' fix 3", tmaeno "OK" 2026-11-14).  Before,
  the pair's method was the mover itself, so its own run was read as the recorder's and "recorded" said only that the
  pass ran over the row's time: 15 of bp2's 21 such lines; and MT-staged-late asked the mover's shared mark whole and
  its pass by the row's vo and label, which its mark (`vo=None label=None`) does not hold.  Now a callee that prints
  (record_task_status_change, "start" and "done" under `jediTaskID={}`): its run of the key on the row's host, cut at
  its entry rows to the calls at the row, each pass read on the calls inside it (the callee runs again in the row's
  second by another pass: MT-exhausted-late's 'toretry' at 11:14:23.613, again at .688), inside the pass's call and
  running at the row's time.  Every own call of the pass is tried so before any is put inside the pass without its
  call named, where the pass's prints cannot bracket it (a loop's next round prints between, getTasksToExecCommand_JEDI
  over its commands; or no print follows on every path): retryTask_JEDI records 'exhausted' at 5353 and at 5365, in
  two branches, and 5365's ran.  A callee that
  prints nothing (recordStatusChange): the pass's records just before and just after the call hold the row's time
  (`which_ran.Moment` in `inside_call`), said as the call's place, not a run of it.  Neither shown: not decided, and
  nothing asked of the mover's marks.

Premises not read:
- *The host's log clock is the database's to the millisecond.*  The rows above fell inside their recorders' runs to
  the millisecond on the same host; elsewhere it is measured to the second only (recorded.py, JEDI_CLOCKS).
- *The recorder's runs are in the records.*  Its methods' logs are asked on the row's host near the row, whole, as
  K67 asks them; where they are not answered the asks are kept and the pass is read as before.
- *The row's recorder is called after one of the mover's own arms.*  *Changed (A1, 2026-11-15, the analyzer
  handover's out/gm/qk-design.md, design A, tmaeno "OK" 2026-11-15):* at the row that began the value's time, where
  none of the mover's arms' pairs places it, the pairs of another writer's arm that may write the value (the value, or
  one known only at run time) are read too, where the map's reach goes from the mover's function into that arm's by
  calls alone (`Rerun._entering_recorders`, `Rerun._reached`): TaskCommando's pass that wrote 'exhausted' through
  retryTask_JEDI (MT-exhausted-late, 09:33:01.716; its arms 181 and 197 name updateTask_JEDI at 201) is that row's
  pass, the recorder's run placed inside it by time, its call not named.  At the move the mover's own arms alone are
  read, as before.  A recorder that prints nothing leaves no run to place: MJ-starting-late's update_job pass at
  08:28:00, inside which updateJobStatus's recordStatusChange (silent) most likely recorded 'starting', stays one of
  the value's time, and a line says so.
- *A pass is one execution.*  A run with no entry row is not cut (JobGenerator's `<jediTaskID=... datasetID=...>` on
  aipanda081, 51 records in 9 bursts over two days, MT-throttled-stuck), and is read whole as before: not decided here.
- *Between the first row of the value and a row writing it again, nothing is read.*  The window opens at the second
  row; a pass wholly between the two is not read.  None of the live cases has one.
- *A level-0 callee the map places in no log writes to its caller's.*  BaseModule's record_task_status_change is a
  mixin's, its logger its object's: the map's reach enters it as the caller's classes (`runs_as`), so it is read in the
  caller's logs (JediDBProxy.log for getTasksToExecCommand_JEDI).
- *Nothing else writes the key's row on the host in the milliseconds around a silent call.*  recordStatusChange
  prints nothing: the row between updateJobStatus's prints around 484 is the call's place only.

*Changed (P69, 2026-11-19, the investigator's u13 NJ-merging-late 2, NJ-starting-late 2, NT-finishing-late 3, delegated
design):* a run no entry row cut under a mark its method's calls share (the door's `Log.partial`) is cut where its
records stop for a minute, each part a pass (`which_ran.shared_mark_parts`, `minute_parts`, in `passes_of`; a
premise, said: no two calls fall within a minute): getTasksToExecCommand_JEDI's runs under `< vo=None label=None >`
hold hours of calls (aipanda088's 14:12 .. 21:00).  A run its entry row cut into one pass is that pass (a copy, not
the run), and is not cut again.  Any other uncut run stays whole -- one execution of a function with no entry row may
pause a minute (ContentsFeeder's feed_contents_to_tasks waits on its file listing: 2127 records in 14 minutes, 60 s
between "get files" and "got ... files"; cutting every uncut run split it, measure p69m) -- and where it holds an edge
of the value's time with no pause of a minute it is read as one execution there (`_stay_edges`, `_burst_parts`; the
same premise), not left undecided: NJ-merging-late's Adder run on aipanda099 (05:05:05 .. 05:05:14) holding the move
at 05:05:12.903.  One that pauses there stays undecided (K76): NT-defined-late's ContentsFeeder run on aipanda086
(15:57 .. 16:21, five pauses, each after a "get files"; cutting it there read its parts as passes, measure p69n),
MT-scouting-stuck's JobGenerator run (08:42 .. 14:46, several executions under one mark).  A caller whose every run mark is the key alone (`'{}'`, its
hole holding the key's column: the Adder's `str(self.job_id)`) has the key on every line, judgement 3's prints premise
held (`bare_key_mark`): NJ-merging-late now says process_job_report did not run on the merge job before that run, and
stops on what made it run then (K55).

*Changed (P101, 2026-11-23, the investigator's u26a MT-throttled-late 1):* where the callee's run inside the pass is
not placed by the pass's prints (`_own_call_pass`, not *placed*), the line named the Recorder's caller as the call
that recorded the row -- "release_task_on_hold calling record_task_status_change" for the 'throttled' row
throttleTask_JEDI's 2972 recorded, in one pass making both calls.  The Recorder is a call the pass can make, not one
shown, so the line now says which call of the pass made it is not read, naming the Recorder's among them.
