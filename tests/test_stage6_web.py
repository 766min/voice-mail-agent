from test_stage5_api import make_client, make_wav
from voice_mail.presentation.routers.web import router as web_router


def web_client(tmp_path):
    client = make_client(tmp_path)
    client.app.include_router(web_router)
    return client


def test_form_submit_redirects_to_result_page(tmp_path):
    client = web_client(tmp_path)

    res = client.post(
        "/voice-mail",
        data={"thread_id": "web-1"},
        files={"audio": ("memo.wav", make_wav(), "audio/wav")},
        follow_redirects=False,
    )
    assert res.status_code == 303
    assert res.headers["location"].endswith("/voice-mail/web-1")

    page = client.get("/voice-mail/web-1")
    assert page.status_code == 200
    assert "SENT" in page.text
    assert "minji@example.com" in page.text
    assert "실행 이력" in page.text


def test_errors_render_on_the_form_page(tmp_path):
    client = web_client(tmp_path)

    bad = client.post("/voice-mail", data={"thread_id": "web-mp3"}, files={"audio": ("a.mp3", b"ID3\x04" + b"\x00" * 20, "audio/mpeg")})
    assert bad.status_code == 415
    assert "WAV 파일만 받습니다." in bad.text
    assert 'value="web-mp3"' in bad.text   # 입력한 thread_id가 다시 채워진다

    missing = client.get("/voice-mail/nobody")
    assert missing.status_code == 404
    assert "실행 이력이 없습니다" in missing.text
