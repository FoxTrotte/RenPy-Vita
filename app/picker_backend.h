/*
 * picker_view's drawing on the app's VitaGL renderer (renderer/renderer.h):
 * the picker in eboot.bin and, since R7-3, renpy7.bin's starting screen
 * (D-068). The renderer must be initialised.
 */
#ifndef RENPYVITA_PICKER_BACKEND_H
#define RENPYVITA_PICKER_BACKEND_H

#include "app/picker_view.h"

UiBackend picker_backend(void);

#endif
