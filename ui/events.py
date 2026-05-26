from textual.message import Message


class PipelineEvent(Message):
    """Emitted from the worker thread when the pipeline reports progress."""
    def __init__(self, data: dict, **kwargs) -> None:
        super().__init__(**kwargs)
        self.data = data


class PipelineDone(Message):
    """Emitted when the pipeline finishes — carries the full result dict."""
    def __init__(self, result: dict, **kwargs) -> None:
        super().__init__(**kwargs)
        self.result = result
