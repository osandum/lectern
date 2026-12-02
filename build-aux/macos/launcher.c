/* Lectern.app's executable: runs Lectern with Python embedded in this
 * process.
 *
 * macOS takes a running app's Dock icon, menu-bar name and document types
 * from the bundle its *executable* lives in. Homebrew's python3 re-executes
 * itself inside the framework's Python.app, so starting Lectern through it
 * -- or through any script that ends up running it -- shows "Python" and
 * the Python icon whatever Lectern.app says. Embedding the interpreter here
 * keeps the process in Lectern.app.
 *
 * LECTERN_PYTHON is the python of the venv Lectern is installed in, given
 * at compile time (-DLECTERN_PYTHON=...). Naming it as the program is what
 * makes Python find that venv's pyvenv.cfg, and with it Lectern and its
 * dependencies, exactly as if that python had been run.
 *
 * Link it with -Wl,-rpath,<Homebrew prefix>/lib (build-app.sh does). The
 * GObject typelibs name their libraries by bare filename, which dyld looks
 * up in the main executable's rpaths; Homebrew's python binary carries that
 * rpath, and without it here every `from gi.repository import ...` fails.
 *
 * Running Lectern in the bundle's own executable is also what fixes the two
 * GTK problems a prototype .app ran into (#45): with the process being
 * Python.app, Finder's open event never reached do_open, and presenting a
 * window re-activated the app in a loop. Neither happens from here.
 */
#define PY_SSIZE_T_CLEAN
#include <Python.h>

#ifndef LECTERN_PYTHON
#error "compile with -DLECTERN_PYTHON=\"/path/to/venv/bin/python\""
#endif

int main(int argc, char **argv)
{
    PyConfig config;
    PyConfig_InitPythonConfig(&config);
    /* The arguments are documents for Lectern, not options for Python. */
    config.parse_argv = 0;

    PyStatus status = PyConfig_SetBytesString(&config, &config.program_name, LECTERN_PYTHON);
    if (!PyStatus_Exception(status))
        status = PyConfig_SetBytesArgv(&config, argc, argv);
    if (!PyStatus_Exception(status))
        status = PyConfig_SetString(&config, &config.run_module, L"lectern.main");
    if (!PyStatus_Exception(status))
        status = Py_InitializeFromConfig(&config);
    PyConfig_Clear(&config);

    if (PyStatus_Exception(status))
        Py_ExitStatusException(status);
    return Py_RunMain();
}
