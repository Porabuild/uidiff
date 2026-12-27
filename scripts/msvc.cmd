@echo off
rem Called from the Windows CI job. Keep the MSVC environment inside its cmd process.
set "VS_DEV_SETUP="
for /f "usebackq delims=" %%i in (`"%ProgramFiles(x86)%\Microsoft Visual Studio\Installer\vswhere.exe" -latest -products * -prerelease -find Common7\Tools\VsDevCmd.bat`) do set "VS_DEV_SETUP=%%i"
if not defined VS_DEV_SETUP (
    echo Visual Studio developer command prompt not found. 1>&2
    exit /b 1
)
call "%VS_DEV_SETUP%" -arch=x64 -host_arch=x64 -no_logo || exit /b 1
if /I not "%VSCMD_ARG_TGT_ARCH%"=="x64" exit /b 1
where cl.exe || exit /b 1
where clang.exe || exit /b 1
where lld-link.exe || exit /b 1
exit /b 0
