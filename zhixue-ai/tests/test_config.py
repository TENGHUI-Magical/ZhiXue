from app.config import Settings


def test_ocr_defaults_match_contract(monkeypatch, tmp_path) -> None:
    monkeypatch.chdir(tmp_path)
    for key in ("OCR_MAX_IMAGE_BYTES", "OCR_MAX_SIDE", "OCR_CONFIDENCE_ALERT"):
        monkeypatch.delenv(key, raising=False)
        monkeypatch.delenv(key.lower(), raising=False)
    settings = Settings()
    assert settings.ocr_max_image_bytes == 5 * 1024 * 1024
    assert settings.ocr_max_side == 1600
    assert settings.ocr_confidence_alert == 0.75
