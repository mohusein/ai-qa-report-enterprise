import DialerCalibrator as dialers


def test_each_dialer_forces_the_correct_active_calibration(monkeypatch):
    calls = []
    monkeypatch.setattr(dialers, "grade_program_call", lambda **kwargs: calls.append(kwargs) or {
        "score": 89, "overall_status": "PASS",
    })
    expected = {
        "Red Vici": "VA",
        "Blue Vici": "DEBT",
        "Green Vici": "MAGNOLIA",
    }
    for dialer, program in expected.items():
        result = dialers.get_calibrator(dialer).grade("transcript", {})
        assert result["overall_status"] == "PASS"
        assert calls[-1]["forced_program"] == program
