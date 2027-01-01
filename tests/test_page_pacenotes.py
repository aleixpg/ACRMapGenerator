"""The page's pacenotes: a change is neither lost nor put into another stage while the calls are computed."""

from browser_page import use

# the calls are not drawn: the stand-in's have no places
START = """
  for (const f of ["draw", "showDrive", "showSaved"]) notes[f] = () => {};
  app.notes = { ASS1: ["one"], ASS2: ["two"] };
  await openProject("A"); setStep(STEP.notes); await pickStage("SS1");
  const add = (id) => notes.setEdits([...notes.view.edits, { id }]);
"""


def test_two_quick_changes_are_both_kept(tmp_path):
    notes, undone, shown = use(
        tmp_path,
        START
        + """
  app.delay.set_pacenote_edits = 300;
  const first = add("a");
  await wait(50);
  await add("b"); await first;
  const kept = app.notes.ASS1;
  await notes.undoLast();
  return [kept, app.notes.ASS1, notes.view.edits.map((e) => e.id)];""",
    )
    assert notes == ["one", "a", "b"]
    assert undone == shown == ["one", "a"]


def test_a_change_while_the_next_stage_is_read_does_not_go_into_it(tmp_path):
    first, second, shown = use(
        tmp_path,
        START
        + """
  app.delay.pacenote_view = 500;
  const picked = pickStage("SS2");
  await wait(100);
  if (notes.view) await add("late");
  await picked;
  return [app.notes.ASS1, app.notes.ASS2, notes.view.edits.map((e) => e.id)];""",
    )
    assert (first, second, shown) == (["one"], ["two"], ["two"])


def test_a_change_refused_leaves_the_calls_as_kept(tmp_path):
    kept, shown, undo = use(
        tmp_path,
        START
        + """
  app.answers.set_pacenote_edits = () => ({ error: "no" });
  await add("a"); await wait(200);
  return [app.notes.ASS1, notes.view.edits.map((e) => e.id), notes.undo.length];""",
    )
    assert (kept, shown, undo) == (["one"], ["one"], 0)


def test_a_second_change_of_the_same_call_goes_on_from_the_first(tmp_path):
    sent = use(
        tmp_path,
        START
        + """
  app.delay.set_pacenote_edits = 300;
  const call = { mid: [9, 42], severity: "3", direction: "left", modifiers: [] };
  const change = (patch) => {
    const mine = notes.editOf(call);
    return notes.setEdits([...notes.view.edits.filter((e) => e !== mine), mine ? { ...mine, ...patch } : { at: call.mid, ...patch }]);
  };
  app.calls = [];
  const first = change({ severity: "4" });
  await change({ cut: "cut" }); await first;
  return app.calls.filter((c) => c[0] === "set_pacenote_edits").at(-1)[2];""",
    )
    assert sent[1:] == [{"at": [9, 42], "severity": "4", "cut": "cut"}]
