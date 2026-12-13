# ruff: noqa: F811
"""Job `animate_script`: LLM menulis, HyperFrames merender, hasilnya dipakai video (K-100)."""

import threading

import pytest
from sqlalchemy import text

from klipin import animation, script_video
from klipin.config import get_config
from klipin.media import hyperframes
from klipin.providers.llm import AnimationSource
from klipin.providers.llm.fake import FakeSceneAnimator
from klipin.worker.loop import claim, run_job
from tests.integration.test_job_render_script import (  # noqa: F401
    files,
    library,
    output_path,
    probe,
    render,
)
from tests.integration.test_job_voice_script import (  # noqa: F401
    URL,
    _llm_key,
    approved,
    make_voice,
    run_next,
)


@pytest.fixture
def animator(monkeypatch):
    fake = FakeSceneAnimator()
    monkeypatch.setattr(script_video, "get_scene_animator", lambda _engine: fake)
    return fake


def voiced(api, engine, visuals=("Laut", "Karang", "Pantai")) -> int:
    script_id = approved(api, [f"Adegan nomor {i}." for i in range(len(visuals))])["id"]
    scenes = api.post(f"{URL}/{script_id}/reopen").json()["scenes"]
    for scene, visual in zip(scenes, visuals, strict=True):
        scene["visual"] = visual
    api.patch(f"{URL}/{script_id}", json={"scenes": scenes})
    api.post(f"{URL}/{script_id}/approve")
    assert make_voice(api, engine, script_id)["status"] == "succeeded"
    return script_id


def animate(api, engine, script_id, **body):
    resp = api.post(f"{URL}/{script_id}/animate", json=body)
    assert resp.status_code == 202, resp.text
    return run_next(engine, heavy=True)


def state(api, script_id) -> dict:
    return api.get(f"{URL}/{script_id}/video").json()


def ids(api, script_id) -> list[int | None]:
    return [s["animation"] and s["animation"]["id"] for s in state(api, script_id)["scenes"]]


def test_fills_only_empty_scenes_and_renders(api, engine, library, animator):
    script_id = voiced(api, engine)
    api.put(f"{URL}/{script_id}/scenes/1/visual", json={"asset_id": library["lebar.png"]})
    job = animate(api, engine, script_id)
    assert job["status"] == "succeeded", job["error_message"]
    assert sorted(c.number for c in animator.calls) == [1, 3]
    scenes = state(api, script_id)["scenes"]
    assert [bool(s["animation"]) for s in scenes] == [True, False, True]
    media = api.get(f"/api/v1/media/scripts/{script_id}/animations/{scenes[0]['animation']['id']}")
    assert media.status_code == 200 and media.headers["content-type"] == "video/mp4"
    assert api.post(f"{URL}/{script_id}/animate", json={}).status_code == 409  # sudah penuh
    assert render(api, engine, script_id)["status"] == "succeeded"
    video = state(api, script_id)
    assert video["outdated"] is False
    frames = int(probe(output_path(engine, script_id))["video"]["nb_read_frames"])
    assert frames == round(video["total_ms"] * 30 / 1000)


def test_redo_one_scene_with_note(api, engine, animator):
    script_id = voiced(api, engine)
    animate(api, engine, script_id)
    before = ids(api, script_id)
    animator.calls.clear()
    job = animate(api, engine, script_id, scene=1, note="teksnya ketutup")
    assert job["status"] == "succeeded"
    (call,) = animator.calls
    assert call.number == 2 and call.note == "teksnya ketutup" and call.previous is not None
    after = ids(api, script_id)
    assert after[0] == before[0] and after[2] == before[2] and after[1] not in before
    folder = get_config().klipin_home / "scripts" / str(script_id) / "animation"
    assert {int(p.stem) for p in folder.iterdir()} == set(after)  # versi lama dibersihkan


def test_image_and_animation_replace_each_other(api, engine, library, animator):
    script_id = voiced(api, engine)
    animate(api, engine, script_id)
    put = api.put(f"{URL}/{script_id}/scenes/0/visual", json={"asset_id": library["tegak.jpg"]})
    assert put.json()["scenes"][0]["animation"] is None
    animate(api, engine, script_id, scene=0)
    scene = state(api, script_id)["scenes"][0]
    assert scene["animation"] and scene["asset"] is None


def test_one_failure_keeps_the_rest_and_retry_continues(api, engine, animator):
    script_id = voiced(api, engine, ("Laut", "[gagal] karang", "Pantai"))
    job = animate(api, engine, script_id)
    assert job["status"] == "failed"
    assert "adegan 2: penyedia LLM membalas HTTP 503" in job["error_message"]
    assert [bool(i) for i in ids(api, script_id)] == [True, False, True]
    animator.calls.clear()
    assert api.post(f"/api/v1/jobs/{job['id']}/retry").status_code == 202
    run_next(engine, heavy=True)
    assert {c.number for c in animator.calls} == {2}


def test_broken_scene_sent_back_to_llm_once(api, engine, monkeypatch):
    class Clumsy(FakeSceneAnimator):
        def animate(self, inp):
            good = super().animate(inp)
            return good if inp.errors else AnimationSource(good.css, good.html, "fetch('x')")

    class Hopeless(FakeSceneAnimator):
        def animate(self, inp):
            good = super().animate(inp)
            return AnimationSource(good.css, good.html + "<p>gagal-animasi</p>", good.js)

    for fake, status, calls in ((Clumsy(), "succeeded", 2), (Hopeless(), "failed", 2)):
        monkeypatch.setattr(script_video, "get_scene_animator", lambda _e, f=fake: f)
        script_id = voiced(api, engine, ("Laut",))
        job = animate(api, engine, script_id)
        assert job["status"] == status and len(fake.calls) == calls
        assert fake.calls[1].errors and fake.calls[1].previous is not None
    assert "page_error" not in job["error_message"] and "page_error" in job["log_tail"]


def test_cancel_leaves_no_animation(api, engine, animator):
    script_id = voiced(api, engine)
    job_id = api.post(f"{URL}/{script_id}/animate", json={}).json()["id"]
    ctx = claim(engine, heavy=True)
    api.post(f"/api/v1/jobs/{job_id}/cancel")
    ctx.cancel_event.set()
    run_job(ctx)
    assert ids(api, script_id) == [None] * 3
    folder = get_config().klipin_home / "scripts" / str(script_id)
    assert [p.name for p in folder.iterdir()] == ["voice"]


def test_requirements(api, engine, animator, monkeypatch):
    script_id = approved(api, ["Satu."])["id"]
    url = f"{URL}/{script_id}/animate"
    assert "suara" in api.post(url, json={}).json()["error"]["message"].lower()
    make_voice(api, engine, script_id)
    assert api.post(url, json={"scene": 5}).status_code == 404
    monkeypatch.setattr(hyperframes, "available", lambda: False)
    resp = api.post(url, json={})
    assert resp.status_code == 409 and "pnpm install" in resp.json()["error"]["message"]
    assert "pnpm install" in state(api, script_id)["animator_problem"]


def test_palette(api, engine, animator):
    script_id = voiced(api, engine, ("Laut",))
    assert len(state(api, script_id)["palettes"]) == 4
    resp = api.patch(f"{URL}/{script_id}/video", json={"palette": "forest"})
    assert resp.status_code == 200 and resp.json()["palette"] == "forest"
    assert api.patch(f"{URL}/{script_id}/video", json={"palette": "ungu"}).status_code == 400
    animate(api, engine, script_id)
    assert animator.calls[0].colors == animation.PALETTES["forest"][1]


def test_animation_of_other_script_rejected(api, engine, animator):
    a, b = voiced(api, engine, ("Laut",)), voiced(api, engine, ("Pantai",))
    animate(api, engine, a)
    animation_id = ids(api, a)[0]
    assert api.get(f"/api/v1/media/scripts/{b}/animations/{animation_id}").status_code == 404
    scenes = api.post(f"{URL}/{b}/reopen").json()["scenes"]
    scenes[0]["animation_id"] = animation_id
    assert api.patch(f"{URL}/{b}", json={"scenes": scenes}).status_code == 404


def test_old_animation_survives_failed_job(api, engine, animator):
    script_id = voiced(api, engine, ("Laut",))
    animate(api, engine, script_id)
    before = ids(api, script_id)
    animator.animate = lambda inp: (_ for _ in ()).throw(RuntimeError("putus"))
    assert animate(api, engine, script_id, scene=0)["status"] == "failed"
    assert ids(api, script_id) == before
    with engine.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM script_animations")).scalar() == 1


GOOD = AnimationSource(
    css="#bola{position:absolute;left:340px;top:500px;width:400px;height:400px;"
        "border-radius:50%;background:#FCA311}",
    html='<div id="bola"></div>',
    js='tl.fromTo("#bola",{y:0},{y:300,duration:D,ease:"none"},0);')


@pytest.fixture
def real_hyperframes(home, monkeypatch):
    monkeypatch.setenv("KLIPIN_PROVIDERS", "real")
    get_config.cache_clear()
    if not hyperframes.available():
        pytest.skip("hyperframes belum dipasang (pnpm install di frontend)")


def test_real_render_and_check(real_hyperframes, tmp_path):
    cancel = threading.Event()
    folder = tmp_path / "adegan"
    hyperframes.ensure_browser(folder, cancel)
    animation.write_project(folder, GOOD, 30, "navy")
    assert hyperframes.check(folder, cancel)[0] == []
    out = tmp_path / "a.mp4"
    hyperframes.render(folder, 30, out, cancel)
    assert int(probe(out)["video"]["nb_read_frames"]) == 30
    broken = AnimationSource(GOOD.css, GOOD.html, "tidakAda.jalan();")
    animation.write_project(folder, broken, 30, "navy")
    assert any("page_error" in f for f in hyperframes.check(folder, cancel)[0])
    with pytest.raises(hyperframes.HyperframesError):
        hyperframes.render(folder, 30, out, cancel)
