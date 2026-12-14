"""VideoToken budget tools and cloud generation for ComfyUI."""
from .vt_nodes import BatchBudget, CloudClip

NODE_CLASS_MAPPINGS = {
    "VTBatchBudget": BatchBudget,
    "VTCloudClip": CloudClip,
}
NODE_DISPLAY_NAME_MAPPINGS = {
    "VTBatchBudget": "VideoToken • Compare clip budgets",
    "VTCloudClip": "VideoToken • Text to video (estimate first)",
}
__all__ = ["NODE_CLASS_MAPPINGS", "NODE_DISPLAY_NAME_MAPPINGS"]
