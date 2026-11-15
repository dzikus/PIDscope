/* mscms.dll for running pidscope.exe under Wine in tests only (tools/check_exe_windows.sh); not used by the build
 * and not shipped. Qt's windows platform reads the screen's colour profile with these four calls; Wine 11 lacks
 * WcsCreateIccProfile and aborts. Here every screen has no profile, which Qt takes as sRGB. */
#include <windows.h>

__declspec(dllexport) HANDLE WINAPI OpenColorProfileW(void *profile, DWORD access, DWORD share, DWORD creation)
{ (void)profile; (void)access; (void)share; (void)creation; SetLastError(ERROR_FILE_NOT_FOUND); return NULL; }
__declspec(dllexport) BOOL WINAPI CloseColorProfile(HANDLE profile) { (void)profile; return TRUE; }
__declspec(dllexport) BOOL WINAPI GetColorProfileFromHandle(HANDLE profile, BYTE *buf, DWORD *size)
{ (void)profile; (void)buf; if (size) *size = 0; SetLastError(ERROR_INVALID_HANDLE); return FALSE; }
__declspec(dllexport) HANDLE WINAPI WcsCreateIccProfile(HANDLE profile, DWORD flags)
{ (void)profile; (void)flags; SetLastError(ERROR_NOT_SUPPORTED); return NULL; }
