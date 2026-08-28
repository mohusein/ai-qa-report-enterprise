"""
Class for sherpa onnx diarization
needed to identify who is speaking
during the outbound and inbound calls

"""

from dataclasses import dataclass

@dataclass
class SpeakerTurn:
    speaker: str
    start: float
    end: float


class LocalDiarizationProvider:

    #constructor
    def __init__(
            self,
            segmentation_model: str,
            embedding_model: str,
    ):
        self.segmentation_model = segmentation_model
        self.embedding_model = embedding_model
        self._diarizer = None

    def _load_diarizer(self):

        import sherpa_onnx

        if self._diarizer is None:
            diarization_config = sherpa_onnx.OfflineSpeakerDiarizationConfig(
                segmentation=sherpa_onnx.OfflineSpeakerSegmentationModelConfig(
                    pyannote=sherpa_onnx.OfflineSpeakerSegmentationPyannoteModelConfig(
                        model=self.segmentation_model
                    )
                ),
                embedding=sherpa_onnx.SpeakerEmbeddingExtractorConfig(
                    model=self.embedding_model
                ),
                clustering=sherpa_onnx.FastClusteringConfig(
                    num_clusters=2
                ),
            )

            is_valid: bool = diarization_config.validate()

            if not is_valid:
                raise RuntimeError(
                    "Invalid speaker diarization configuration. "
                    "Check the segmentation and embedding model paths."
                )

            self._diarizer = sherpa_onnx.OfflineSpeakerDiarization(
                diarization_config
            )

        return self._diarizer


    def speaker_for_segment(
         self,
         start: float,
         end: float,
         turns: list[SpeakerTurn],
    ) -> str:
        best_speaker = "UNKNOWN"
        best_overlap = 0.0

        for turn in turns:
            overlap_start = max(start, turn.start)
            overlap_end = min(end, turn.end)

            overlap = max(0.0, overlap_end - overlap_start)

            if overlap > best_overlap:
                best_overlap = overlap
                best_speaker = turn.speaker

        return best_speaker

    def diarize(self, audio_path: str) -> list[SpeakerTurn]:
        import librosa
        import soundfile as sf

        diarizer = self._load_diarizer()

        samples, sample_rate = sf.read(
            audio_path,
            dtype="float32",
            always_2d=True,
        )

        samples = samples[:, 0]

        if sample_rate != diarizer.sample_rate:
            samples = librosa.resample(
                samples,
                orig_sr=sample_rate,
                target_sr=diarizer.sample_rate,
            )
            sample_rate = diarizer.sample_rate

        result = diarizer.process(samples).sort_by_start_time()

        turns: list[SpeakerTurn] = []

        for segment in result:
            turns.append(
                SpeakerTurn(
                    speaker=f"SPEAKER_{segment.speaker:02d}",
                    start=float(segment.start),
                    end=float(segment.end),
                )
            )

        return turns

