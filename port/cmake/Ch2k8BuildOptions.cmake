option(CH2K8_CLANG_THINLTO "Use Clang ThinLTO for recompiled game code" OFF)
set(CH2K8_CLANG_SAMPLE_PROFILE "" CACHE FILEPATH "Clang sample profile for recompiled game code")
set(CH2K8_CLANG_SAMPLE_SOURCES "" CACHE STRING "Generated-source basenames covered by the sample profile")
if(CH2K8_CLANG_SAMPLE_PROFILE)
    if(NOT EXISTS "${CH2K8_CLANG_SAMPLE_PROFILE}")
        message(FATAL_ERROR "The CH2K8 Clang sample profile does not exist")
    endif()
    if(NOT CH2K8_CLANG_SAMPLE_SOURCES)
        message(FATAL_ERROR "List the sampled translation units in CH2K8_CLANG_SAMPLE_SOURCES")
    endif()
    set(CH2K8_CLANG_THINLTO ON)
endif()
if(CH2K8_CLANG_THINLTO AND (NOT WIN32 OR NOT CMAKE_CXX_COMPILER_ID STREQUAL "Clang"))
    message(FATAL_ERROR "CH2K8 ThinLTO is supported by the Windows Clang build")
endif()

# Do not rely on CMake's global Release defaults: the pinned SDK/toolchain may
# leave them empty. Apply these to both generated game code and native glue.
function(ch2k8_apply_build_options target_name)
    target_compile_options(${target_name} PRIVATE
        $<$<AND:$<CONFIG:Release,RelWithDebInfo>,$<CXX_COMPILER_ID:Clang,AppleClang,GNU>>:-O2>
        $<$<AND:$<CONFIG:MinSizeRel>,$<CXX_COMPILER_ID:Clang,AppleClang,GNU>>:-Os>
        $<$<AND:$<CONFIG:Release,RelWithDebInfo,MinSizeRel>,$<CXX_COMPILER_ID:MSVC>>:/O2>
        $<$<CXX_COMPILER_ID:Clang,AppleClang,GNU>:-fno-strict-aliasing>
        $<$<CXX_COMPILER_ID:Clang,AppleClang,GNU>:-fwrapv>
        $<$<CXX_COMPILER_ID:Clang,AppleClang>:-ffp-model=strict>
        $<$<CXX_COMPILER_ID:GNU>:-frounding-math>
        $<$<CXX_COMPILER_ID:GNU>:-ffp-contract=off>
        $<$<CXX_COMPILER_ID:MSVC>:/fp:strict>
    )
    target_compile_definitions(${target_name} PRIVATE
        $<$<CONFIG:Release,RelWithDebInfo,MinSizeRel>:NDEBUG>)

    if(CH2K8_CLANG_THINLTO)
        if(target_name STREQUAL "ch2k8_recomp")
            target_compile_options(ch2k8_recomp PRIVATE
                $<$<CONFIG:Release,RelWithDebInfo>:-flto=thin>)
            if(CH2K8_CLANG_SAMPLE_PROFILE)
                get_target_property(generated_sources ch2k8_recomp SOURCES)
                set(sampled_sources ${CH2K8_CLANG_SAMPLE_SOURCES})
                foreach(source IN LISTS generated_sources)
                    get_filename_component(basename "${source}" NAME)
                    if(basename IN_LIST sampled_sources)
                        set_property(SOURCE "${source}" APPEND PROPERTY COMPILE_OPTIONS
                            "$<$<CONFIG:Release,RelWithDebInfo>:-fprofile-sample-use=${CH2K8_CLANG_SAMPLE_PROFILE}>")
                        list(REMOVE_ITEM sampled_sources "${basename}")
                    endif()
                endforeach()
                if(sampled_sources)
                    message(FATAL_ERROR "Unknown CH2K8 sampled translation units: ${sampled_sources}")
                endif()
            endif()
        elseif(target_name STREQUAL "ch2k8")
            target_link_options(ch2k8 PRIVATE
                $<$<CONFIG:Release,RelWithDebInfo>:-fuse-ld=lld>
                $<$<CONFIG:Release,RelWithDebInfo>:-flto=thin>)
        endif()
    endif()
endfunction()
