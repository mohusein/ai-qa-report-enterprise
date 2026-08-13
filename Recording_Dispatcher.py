from sources import RecordingSource


class Recording_dispatcher:

    def __init__(self, source: RecordingSource):
        self._source = source

    def get_source(self) -> RecordingSource:
        return self._source

    def get_calls(self) -> list[dict]:
        return self._source.get_calls()

    def get_call(self, call_id: str) -> dict | None:
        return self._source.get_call(call_id)

    def get_recording(self, call: dict):
        return self._source.get_recording(call)

    def download(self, recording) -> str:
        return self._source.download(recording)

    def metadata(self, call: dict) -> dict:
        return self._source.metadata(call)

    def get_call(self, call_id: str) -> dict | None:
        """Retrieve once call by ID from the selected source"""
        calls = self.get_calls()

        for call in calls:
            if call.get("call_id") == call_id:
                return call

        return None


    def get_recording(self, call: dict):
        """Retrieve the recording associated with a call"""
        if self._source == "green":
            return self._get_green_recording(call)

        if self._source == "blue":
            return self._get_blue_recording(call)

        if self._source == "red":
            return self._get_red_recording(call)

        if self._source == "ytel":
            return self._get_ytel_recording(call)

        raise ValueError(f"unknown recording source: {self._source}")



    def download(self, recording) -> str:
        """Download a recording and return its local file path"""

        if self._source == "green":
            return self._download_green(recording)

        if self._source == "blue":
            return self._download_blue(recording)

        if self._source == "red":
            return self._download_red(recording)

        if self._source == "ytel":
            return self._download_ytel(recording)


        raise ValueError(f"Unknown recording source: {self._source}")

    #-----------------------------------------------------------------
    #Green database
    #-----------------------------------------------------------------

    def _get_green_calls(self) -> list[dict]:
        raise NotImplementedError

    def _get_green_recoding(self, call: dict):
        raise NotImplementedError

    def _download_green(self, recording) -> str:
        raise NotImplementedError

    #------------------------------------------------------------------
    #Blue database
    #------------------------------------------------------------------

    def _get_blue_calls(self) -> list[dict]:
        raise NotImplementedError

    def _get_blue_recording(self, call: dict):
        raise NotImplementedError

    def _download_blue(self, recording) -> str:
        raise NotImplementedError

    #--------------------------------------------------------------------
    #Red database
    #--------------------------------------------------------------------

    def _get_red_calls(self) -> list[dict]:
        raise NotImplementedError

    def _get_red_recording(self, call: dict):
        raise NotImplementedError

    def _download_red(self, recording) -> str:
        raise NotImplementedError

    # --------------------------------------------------------------------
    # Ytel database
    # --------------------------------------------------------------------

    def _get_ytel_calls(self) -> list[dict]:
        raise NotImplementedError

    def _get_ytel_recording(self, call: dict):
        raise NotImplementedError

    def _download_ytel(self, recording) -> str:
        raise NotImplementedError