/* Lets Bambu Studio draw the thumbnails in sliced files on a machine without a screen or graphics card.
 *
 * On Linux, Bambu Studio's command line draws thumbnails in software, through a library called OSMesa. But the copy of
 * GLEW built into it, which looks up the drawing functions, assumes an X11 screen and asks for one through GLX. There
 * is no such screen, so GLEW gives up and the sliced file gets no thumbnails. This library answers those GLX questions
 * as if there were a screen, and passes every other lookup on to OSMesa. bambu_studio_cli.py loads it with LD_PRELOAD.
 *
 * It was written for this repository from the source of Bambu Studio 2.9.2.65: init_gl in
 * src/slic3r/GUI/OpenGLManager.cpp, deps/GLEW and deps/GLFW. All the functions below are needed: without the display
 * answer there are no thumbnails, and without any of the last three Bambu Studio crashes.
 *
 * CI slices a model with check_slicing.py, and fails without a thumbnail. If that happens after changing the Bambu Studio
 * version, compare those three places in the new source and answer whatever else GLEW now asks. To find out whether a new
 * version still needs this library, slice without LD_PRELOAD and look for a thumbnail.
 */
#include <stddef.h>
#include <string.h>
typedef void (*fnptr)(void);
extern fnptr OSMesaGetProcAddress(const char *name);   /* from the preloaded libOSMesa.so.8 */
static int fake_display;
static void *shim_glXGetCurrentDisplay(void) { return &fake_display; }
fnptr glXGetProcAddressARB(const unsigned char *name) {
    const char *n = (const char *)name;
    if (strcmp(n, "glXGetCurrentDisplay") == 0) return (fnptr)shim_glXGetCurrentDisplay;
    if (strncmp(n, "glX", 3) == 0) return NULL;
    return OSMesaGetProcAddress(n);
}
fnptr glXGetProcAddress(const unsigned char *name) { return glXGetProcAddressARB(name); }
int glXQueryVersion(void *dpy, int *major, int *minor) { (void)dpy; if (major) *major = 1; if (minor) *minor = 4; return 1; }
const char *glXGetClientString(void *dpy, int name) { (void)dpy; (void)name; return ""; }
const char *glXQueryExtensionsString(void *dpy, int screen) { (void)dpy; (void)screen; return ""; }
