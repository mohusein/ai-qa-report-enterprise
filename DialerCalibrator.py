"""
interface for dialer llm calibrations
three different calibrator classes are also defined here.
All three are inheriting an abstract method from
DialerCalibrator

"""
from abc import ABC, abstractmethod
from program_calibration import grade_program_call


class DialerCalibrator(ABC):
    """
    Abstract interface implemented by every dialer-specific calibrator.
    """

    dialer: str
    program: str

    @abstractmethod
    def grade(self, transcript: str, metadata: dict) -> dict:
        """
        Grade a transcript using this dialer's calibration profile.
        """
        raise NotImplementedError


class RedVACalibrator(DialerCalibrator):
    """
    Calibration strategy for the Red Vici server.
    """

    dialer = "Red Vici"
    program = "VA"

    def grade(self, transcript: str, metadata: dict) -> dict:
        return grade_program_call(
            transcript=transcript,
            metadata=metadata,
            forced_program=self.program,
        )


class BlueDebtCalibrator(DialerCalibrator):
    """
    Calibration strategy for the Blue Vici server.
    """

    dialer = "Blue Vici"
    program = "DEBT"

    def grade(self, transcript: str, metadata: dict) -> dict:
        return grade_program_call(
            transcript=transcript,
            metadata=metadata,
            forced_program=self.program,
        )


class GreenMortCalibrator(DialerCalibrator):
    """
    Calibration strategy for the Green Vici server.
    """

    dialer = "Green Vici"
    program = "MAGNOLIA"

    def grade(self, transcript: str, metadata: dict) -> dict:
        return grade_program_call(
            transcript=transcript,
            metadata=metadata,
            forced_program=self.program,
        )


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
