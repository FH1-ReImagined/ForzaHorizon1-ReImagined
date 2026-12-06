# llvm-rc without its own preprocessing (#1040). Include after enable_language(RC).
#
# With Ninja, CMake compiles a resource script in two steps (cmake -E cmake_llvm_rc): clang-cl
# preprocesses it into <object>.pp, then llvm-rc compiles that file. By default llvm-rc preprocesses
# the .pp again with clang, and clang rejects the line markers clang-cl wrote when the build
# folder's path has letters outside ASCII: each such byte is an octal escape there ("invalid escape
# sequence in an unevaluated string literal"). cmake_llvm_rc reads llvm-rc's error output only
# after llvm-rc ends, so under ninja the step then never ended. -NO-PREPROCESS skips the second
# pass, which has nothing left to do; llvm-rc still opens the ICON and manifest files itself.
# cmake_llvm_rc gives options matching ^[-/](N|Y) to llvm-rc only, and llvm-rc's options ignore
# case. Microsoft's rc.exe has no such option, so only llvm-rc gets it. A version-suffixed name
# such as llvm-rc-23 is left without the flag (CMake's own test for its llvm-rc route is a
# case-sensitive MATCHES "llvm-rc", so such a name would still take that route); no launcher
# toolchain uses such a name.
get_filename_component(_forza_rc_name "${CMAKE_RC_COMPILER}" NAME_WE)
string(TOLOWER "${_forza_rc_name}" _forza_rc_name)
if(_forza_rc_name STREQUAL "llvm-rc")
    string(APPEND CMAKE_RC_FLAGS " -NO-PREPROCESS")
endif()
