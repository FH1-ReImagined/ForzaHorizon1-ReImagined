# A program shaped like forza.exe's Windows part (#1040), built by run_windows.py inside folders
# whose paths have letters outside ASCII: the same resource script (resources/app.rc.in, with the
# absolute paths of forza.ico and forza.manifest), the linker's own manifest off, clang-cl,
# lld-link, llvm-rc and ninja from the launcher's toolchain file, and a header from the source
# folder (ninja's dependency list). Windows only.
cmake_minimum_required(VERSION 3.25)
project(utf8_paths LANGUAGES CXX)
set(CMAKE_CXX_STANDARD 20)
set(CMAKE_CXX_STANDARD_REQUIRED ON)

# UTF8_TEST_NO_RC: forza's route without a resource compiler: no icon, and the linker merges
# forza.manifest into its own (/MANIFESTINPUT), as forza-recomp/CMakeLists.txt does then.
option(UTF8_TEST_NO_RC "Build as forza.exe is built without a resource compiler" OFF)
if(UTF8_TEST_NO_RC)
    add_executable(utf8_paths main.cpp)
    target_link_options(utf8_paths PRIVATE "/MANIFEST:EMBED"
        "/MANIFESTINPUT:${CMAKE_CURRENT_SOURCE_DIR}/resources/forza.manifest")
else()
    include(CheckLanguage)
    check_language(RC)
    if(NOT CMAKE_RC_COMPILER)
        message(FATAL_ERROR "no resource compiler: this test needs llvm-rc, as forza.exe's icon and manifest do")
    endif()
    enable_language(RC)
    include(cmake/LlvmRc.cmake)   # forza-recomp/cmake/LlvmRc.cmake, copied by run_windows.py
    set(FORZA_ICON_RC "${CMAKE_CURRENT_BINARY_DIR}/forza-icon.rc")
    configure_file(resources/app.rc.in "${FORZA_ICON_RC}" @ONLY)
    set_source_files_properties("${FORZA_ICON_RC}" PROPERTIES
        OBJECT_DEPENDS "${CMAKE_CURRENT_SOURCE_DIR}/resources/forza.ico;${CMAKE_CURRENT_SOURCE_DIR}/resources/forza.manifest")
    add_executable(utf8_paths main.cpp "${FORZA_ICON_RC}")
    target_link_options(utf8_paths PRIVATE "/MANIFEST:NO")
endif()
target_compile_definitions(utf8_paths PRIVATE _CRT_SECURE_NO_WARNINGS)
