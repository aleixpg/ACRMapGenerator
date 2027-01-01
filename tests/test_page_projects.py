"""The page after another project is opened: nothing of the one before is left under a stage of the same name."""

import pytest
from browser_page import use

# SS1's line changed in project A, saved; then project B, whose SS1 is elsewhere
CHANGE = """
  await openProject("A"); await pickStage("SS1");
  await commitLineEdit((c) => { c[0][1] += 0.01; });
"""
OTHER = """
  await openProject("B"); await pickStage("SS1");
"""


def test_undo_does_not_bring_back_a_line_of_the_project_before(tmp_path):
    before, after = use(
        tmp_path,
        CHANGE
        + "await saveFile(); await wait(300);"
        + OTHER
        + "const before = app.projects.B.stages[0].trace; await pressKey('z', { ctrlKey: true });"
        + "return [before, app.projects.B.stages[0].trace];",
    )
    assert after == before


def test_undo_goes_on_after_a_save(tmp_path):
    changed, undone = use(
        tmp_path,
        CHANGE
        + "await saveFile(); await wait(300); const changed = app.projects.A.stages[0].trace[0][1];"
        + "await pressKey('z', { ctrlKey: true }); return [changed, app.projects.A.stages[0].trace[0][1]];",
    )
    assert (changed, undone) == (42.01, 42)


def test_undo_does_not_bring_back_pacenotes_of_the_project_before(tmp_path):
    notes = use(
        tmp_path,
        """
  app.notes = { ASS1: ["of A"], BSS1: ["of B"] };
  for (const f of ["draw", "showDrive", "showSaved", "showVersions", "showMemo", "timelineMark"]) notes[f] = () => {};
  await openProject("A"); setStep(STEP.notes); await pickStage("SS1");
  await notes.setEdits([...notes.view.edits, { id: "new" }]);
  await openProject("B"); await pickStage("SS1");
  await pressKey("z", { ctrlKey: true });
  return app.notes.BSS1;""",
    )
    assert notes == ["of B"]


def test_views_and_3d_are_read_again_for_another_project(tmp_path):
    got = use(
        tmp_path,
        """
  app.answers.terrain_view = () => ({ of: app.open });
  let stale = 0;
  window.viewer3d = { ...window.viewer3d, stale: () => stale++ };
  await openProject("A"); await pickStage("SS1");
  const a = (await viewCache.get("terrain_view", state.stage)).of;
  await openProject("B"); await pickStage("SS1");
  return [a, (await viewCache.get("terrain_view", state.stage)).of, stale];""",
    )
    assert got == ["A", "B", 2]


@pytest.mark.parametrize("name", ["terrain", "replay"])
def test_undo_of_the_other_steps_starts_empty(tmp_path, name):
    got = use(
        tmp_path,
        f"""
  await openProject("A"); await pickStage("SS1");
  {name}.undo.SS1 = [{{}}]; edgeEdit.drawn = [{{ side: "left", coords: [], vertices: [] }}]; edgeEdit.label = "SS1";
  await openProject("B");
  return [Object.keys({name}.undo).length, edgeEdit.drawn.length, edgeEdit.label];""",
    )
    assert got == [0, 0, None]
