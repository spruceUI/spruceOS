/* Stand-ins for libEGL.so and libGLESv2.so, which App/PyUI/launch.sh preloads for PyUI on the
 * Miyoo Mini. libSDL2 is linked against both, and loading the real libGLESv2 (21 MB, a software
 * renderer) reads ~12 MB from the card. PyUI draws with SDL's MMIYOO renderer and never uses GL.
 * These are the functions of both that libSDL2 refers to; each fails.
 *
 *   F="-Os -s -shared -nostdlib -mcpu=cortex-a7 -Wl,-z,max-page-size=4096"
 *   arm-linux-gnueabihf-gcc $F -DEGL -Wl,-soname,libEGL.so    -o libEGL.so    nogl.c
 *   arm-linux-gnueabihf-gcc $F       -Wl,-soname,libGLESv2.so -o libGLESv2.so nogl.c
 */
#define FAILS(name) __attribute__((visibility("default"))) int name(void) { return 0; }
#ifdef EGL
FAILS(eglBindAPI)
FAILS(eglChooseConfig)
FAILS(eglCreateContext)
FAILS(eglCreatePbufferSurface)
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
FAILS(eglUpdateBufferSettings)
#else
FAILS(glReadPixels)
#endif
