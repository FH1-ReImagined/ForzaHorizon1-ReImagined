include_guard(GLOBAL)

# This builds original menu/controller code. It never adds private translation
# include paths. Runtime activation is controlled by forza_native_pause.
option(FORZA_NATIVE_PAUSE "Build the original FH1 native pause menu" ON)

function(forza_validate_native_pause)
    if(FORZA_FH2_NAVIGATION_DIR OR FORZA_FH2_GRID_EVENTS_DIR)
        message(FATAL_ERROR
            "The native menu uses no FH2 inputs. Remove FORZA_FH2_NAVIGATION_DIR "
            "and FORZA_FH2_GRID_EVENTS_DIR from the CMake cache; use FORZA_NATIVE_PAUSE.")
    endif()
endfunction()

function(forza_apply_native_pause target)
    # The donor-based renderer is TU4-specific. The disc's own pause list has a
    # separate implementation and does not use this definition or TU4 donors.
    if(FORZA_NATIVE_PAUSE AND FORZA_TITLE_UPDATE STREQUAL "4")
        target_compile_definitions(${target} PRIVATE FORZA_NATIVE_PAUSE=1)
    elseif(FORZA_NATIVE_PAUSE AND FORZA_TITLE_UPDATE STREQUAL "0")
        set(disc_home "${CMAKE_CURRENT_FUNCTION_LIST_DIR}/../src/disc/pause_home.cpp")
        # pause_hooks.cpp (in every disc build) then also calls the Home rows from its hooks.
        set(disc_hooks "${CMAKE_CURRENT_FUNCTION_LIST_DIR}/../src/disc/pause_hooks.cpp")
        target_sources(${target} PRIVATE "${disc_home}")
        set_source_files_properties("${disc_home}" "${disc_hooks}" PROPERTIES
            COMPILE_DEFINITIONS FORZA_DISC_PAUSE_HOME=1)
    endif()
endfunction()
