"""The page's edits of a stage: none is lost, and none goes into another stage."""

from browser_page import use

LINE = (
    "const lat = (k, label = 'SS1') => +app.projects.A.stages.find((s) => s.label === label).trace.at(k)[1].toFixed(6);"
)
# Build without its drawing: the stand-in has no built road
BUILD = (
    """
  for (const f of ["drawPins", "renderBuilt", "loadSidePreview"]) window[f] = () => {};
  build.select = async (o) => { state.stage = o; markSelected(); };
  const refine = (to) => editVerts((vs) => vs.push({ lat: to, lon: vs.pop().lon, touched: true })); // the last point
  const begin = () => startEditing(state.stage);
"""
    + LINE
)


def test_undo_in_build_keeps_a_later_edit_of_route(tmp_path):
    edited, after = use(
        tmp_path,
        BUILD
        + """
  await openProject("A"); await pickStage("SS1"); setStep(STEP.build); await wait(200);
  begin(); refine(42.5); await wait(200);
  setStep(STEP.route); await pickStage("SS1");
  await commitLineEdit((c) => { c[0][1] = 42.7; }); await wait(200);
  setStep(STEP.build); await wait(200);
  const edited = [lat(0), lat(-1)];
  await pressKey("z", { ctrlKey: true });
  return [edited, [lat(0), lat(-1)]];""",
    )
    assert edited == [42.7, 42.5]
    assert after == [42, 42.5]  # the Route edit, the last one, is taken back; the refining stays


def test_redo_in_build_after_the_refining_has_ended(tmp_path):
    got = use(
        tmp_path,
        BUILD
        + """
  await openProject("A"); await pickStage("SS1"); setStep(STEP.build); await wait(200);
  togglePins(true); begin(); refine(42.5); await wait(200); togglePins(false);
  await pressKey("z", { ctrlKey: true }); const undone = lat(-1);
  await pressKey("y", { ctrlKey: true });
  return [undone < 42.1, lat(-1), app.projects.A.stages[0].trace.length > 1];""",
    )
    assert got == [True, 42.5, True]


def test_a_waiting_refining_goes_into_its_own_stage(tmp_path):
    first, second = use(
        tmp_path,
        BUILD
        + """
  await openProject("A"); await pickStage("SS1"); setStep(STEP.build); await wait(200);
  begin(); app.delay.set_line = 200;
  refine(42.5); refine(42.6);
  await pickStage("SS2"); await wait(600);
  return [lat(-1), lat(-1, "SS2")];""",
    )
    assert first == 42.6
    assert second < 42.1


def test_what_waits_for_a_build_goes_on_after_the_save_before_it(tmp_path):
    ran = use(
        tmp_path,
        """
  await openProject("A"); await pickStage("SS1");
  await commitLineEdit((c) => { c[0][1] += 0.01; });
  let running = true, ran = 0;
  const job = () => ({ running, state: running ? "running" : "done", stage: "aaa_ss1", stages: ["aaa_ss1"], errors: {}, seconds: 1 });
  app.answers.build = app.answers.build_status = job;
  app.answers.build_states = () => ({ stages: { SS1: { state: "none", todo: [] } }, job: null });
  await ensureStageIr(state.stage, "pacenotes", () => ran++);
  running = false;
  await wait(1500);
  return ran;""",
    )
    assert ran == 1


def test_a_look_answered_late_does_not_show_under_another_stage(tmp_path):
    asked, shown = use(
        tmp_path,
        """
  await openProject("A"); await pickStage("SS1");
  terrain.render = () => {};
  app.answers.set_look = (label) => ({ stage: { file: null, of: label } });
  app.delay.set_look = 200;
  terrain.look = { of: "none" };
  const first = terrainSetLook({ a: 1 }), second = terrainSetLook({ a: 2 });
  await pickStage("SS2");
  await first; await second;
  return [app.calls.filter((c) => c[0] === "set_look").map((c) => c[1]), terrain.look.of];""",
    )
    assert asked == ["SS1", "SS1"]
    assert shown == "none"


def test_moving_the_work_folder_asks_about_edits_first(tmp_path):
    moved = use(
        tmp_path,
        """
  await openProject("A"); await pickStage("SS1");
  await commitLineEdit((c) => { c[0][1] += 0.01; });
  app.answers.choose_work_dir = () => ({ ask: { folder: "D:/x", projects: ["A"], bytes: 1, same_drive: true } });
  app.answers.set_work_dir = () => ({ projects_dir: "D:/x", notes: [] });
  $("st-change").onclick();
  await wait(300); closeDialog("move-dialog", "move");
  await wait(300);
  const asked = [...document.querySelectorAll("dialog[open]")].map((d) => d.id);
  closeDialog("leave-dialog", "cancel");
  await wait(300);
  return [asked, app.calls.filter((c) => c[0] === "set_work_dir").length];""",
    )
    assert moved == [["leave-dialog"], 0]
