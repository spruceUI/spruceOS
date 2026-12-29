/* Stand-ins for libEGL.so and libGLESv2.so, which App/PyUI/launch.sh preloads for PyUI on the
 * Miyoo Mini. libSDL2 is linked against both, and loading the real libGLESv2 (21 MB, a software
 * renderer) reads ~12 MB from the card. PyUI draws with SDL's MMIYOO renderer and never uses GL.
 * These are the EGL functions libSDL2 refers to; each fails. It refers to none of libGLESv2's.
 *
 *   F="-target arm-linux-gnueabihf.2.28 -mcpu=cortex_a7 -Os -s -shared -nostdlib -Wl,-z,max-page-size=4096"
 *   zig cc $F -DEGL -Wl,-soname,libEGL.so    -o libEGL.so    nogl.c
 *   zig cc $F       -Wl,-soname,libGLESv2.so -o libGLESv2.so nogl.c
 */
#ifdef EGL
#define FAILS(name) __attribute__((visibility("default"))) int name(void) { return 0; }
FAILS(eglBindAPI)
FAILS(eglChooseConfig)
FAILS(eglCreateContext)
FAILS(eglCreateWindowSurface)
FAILS(eglDestroyContext)
FAILS(eglDestroySurface)
FAILS(eglGetDisplay)
FAILS(eglGetError)
FAILS(eglGetProcAddress)
FAILS(eglInitialize)
FAILS(eglMakeCurrent)
FAILS(eglSwapBuffers)
FAILS(eglSwapInterval)
FAILS(eglTerminate)
#else
__attribute__((visibility("default"))) int spruce_nogl;
#endif
