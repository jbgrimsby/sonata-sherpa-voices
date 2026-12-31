"""Explicit new clone ABI;every existing checkpoint uses its original factory."""
def create_pocket_engine(**arguments):
    if arguments.get('language')=='persian-v2-public-087cf633':
        # Same helper-local module search used by other model adapters;only
        # initialized when this NEW model is explicitly selected/cloned.
        import sys
        from pathlib import Path
        folder=str(Path(__file__).resolve().parent)
        if folder not in sys.path:sys.path.insert(0,folder)
        from pocket_persian_public import PublicPersianPocket
        return PublicPersianPocket(**arguments)
    # Choose the known import context explicitly. A broken packaged dependency
    # must propagate,not silently try a different top-level module.
    if __package__:from .pocket_cpp_engine import create_pocket_engine as original
    else:from pocket_cpp_engine import create_pocket_engine as original
    return original(**arguments)
