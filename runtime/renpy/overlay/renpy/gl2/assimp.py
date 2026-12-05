# RenPy-Vita stand-in for the upstream Cython module renpy.gl2.assimp.
#
# Upstream builds renpy/gl2/assimp.pyx against the assimp C++ library to load
# 3D glTF models (GLTFModel). That library is not available for the Vita and
# the feature is out of the initial scope (docs/feature_matrix.md). The engine
# imports this module unconditionally (renpy.import_all, defaultstore) and
# calls three housekeeping hooks every frame/prediction cycle, so those hooks
# exist and do nothing; any attempt to actually use a model fails loudly
# rather than drawing something different.

UNSUPPORTED = "GLTFModel (3D models via assimp) is not supported by RenPy-Vita."


def free_memory():
    pass


def finish_predict():
    pass


def preload():
    pass


class GLTFModel(object):
    def __init__(self, *args, **kwargs):
        raise NotImplementedError(UNSUPPORTED)
