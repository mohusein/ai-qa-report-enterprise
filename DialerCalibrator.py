"""
Interface for dialer LLM calibrations.

Three dialer-specific calibrator classes are defined here.
All three polymorphically inherit the shared grade() implementation
from DialerCalibrator.
"""

from program_calibration import grade_program_call


"""
Concrete base class for dialer LLM calibrations.

Provides shared grading behavior that is inherited polymorphically
by the dialer-specific calibrator classes.
"""
class DialerCalibrator():
    """
    Base class for every dialer-specific calibrator.
    """

    dialer: str
    program: str

    """concrete method shared by dialer-specific calibrators"""
    def grade(self, transcript: str, metadata: dict) -> dict:
        return grade_program_call(
            transcript=transcript,
            metadata=metadata,
            forced_program=self.program,
        )


class RedVACalibrator(DialerCalibrator):
    """
    Calibration strategy for the Red Vici server.
    """

    dialer = "Red Vici"
    program = "VA"


class BlueDebtCalibrator(DialerCalibrator):
    """
    Calibration strategy for the Blue Vici server.
    """

    dialer = "Blue Vici"
    program = "DEBT"



class GreenMortCalibrator(DialerCalibrator):
    """
    Calibration strategy for the Green Vici server.
    """

    dialer = "Green Vici"
    program = "MAGNOLIA"




CALIBRATORS = {
    RedVACalibrator.dialer: RedVACalibrator(),
    BlueDebtCalibrator.dialer: BlueDebtCalibrator(),
    GreenMortCalibrator.dialer: GreenMortCalibrator(),
}


def get_calibrator(dialer: str) -> DialerCalibrator:
    """
    Return the calibrator assigned to a dialer.

    Raises:
        ValueError: if the dialer does not have a configured calibration.
    """

    try:
        return CALIBRATORS[dialer]
    except KeyError as exc:
        raise ValueError(
            f"No calibrator configured for dialer: {dialer}"
        ) from exc
