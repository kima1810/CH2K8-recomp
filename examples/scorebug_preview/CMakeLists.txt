cmake_minimum_required(VERSION 3.25)
project(scorebug_preview LANGUAGES C CXX)
if(NOT WIN32)
    message(FATAL_ERROR "The preview provider requires the Windows runtime")
endif()
set(SCOREBUG_EXECUTABLE "" CACHE FILEPATH "Exact pristine CH2K8 executable targeted by this DLL")
set(SCOREBUG_GENERATED_DIR "${CMAKE_CURRENT_SOURCE_DIR}/../../port/generated/default"
    CACHE PATH "Generated headers for the targeted ZMO-beta1 revision")
if(NOT EXISTS "${SCOREBUG_EXECUTABLE}")
    message(FATAL_ERROR "Provide the matching pristine ZMO-beta1 executable")
endif()
set(SCOREBUG_LINK_MAP "${SCOREBUG_EXECUTABLE}.map" CACHE FILEPATH "Link map for the target executable")
if(NOT EXISTS "${SCOREBUG_LINK_MAP}")
    message(FATAL_ERROR "Provide the link map for the pristine executable")
endif()
file(STRINGS "${SCOREBUG_LINK_MAP}" compiled_scorebug
    REGEX "mod_scorebug_elements\\.cpp\\.obj|Ch2k8ScorebugRuntime")
if(compiled_scorebug)
    message(FATAL_ERROR "The target executable contains the old compiled-in scorebug")
endif()
foreach(match_rule_target IN ITEMS
        sub_84A06F98 sub_84B84208 sub_848AAC20 sub_84D54950 sub_84CF4750 sub_84D0BFD0
        sub_84D02E40 sub_84D004E8 sub_84BE1870 sub_84BE8048
        sub_84BCBF40 sub_84BCBFF0 sub_84BCC168
        sub_84BF1E90 sub_84BF07C0 sub_84BE7BC8 sub_84BE7C98 sub_84BE1C18 sub_847E3418
        sub_84BD5EF0 sub_84743D98 sub_84743D00 sub_84C8AE90 sub_84C8B8E8
        sub_84BE8108 sub_84BD6F68 sub_84BF0580 sub_84BEFB00
        sub_84CFC970 sub_84CF6950 sub_84CF4758)
    file(STRINGS "${SCOREBUG_LINK_MAP}" match_rule_symbol
        REGEX "^ +[0-9A-Fa-f]+:[0-9A-Fa-f]+ +${match_rule_target} +")
    if(NOT match_rule_symbol)
        message(FATAL_ERROR "The target link map is missing ${match_rule_target}")
    endif()
endforeach()
file(SHA256 "${SCOREBUG_EXECUTABLE}" SCOREBUG_EXECUTABLE_SHA256)
find_package(rexglue CONFIG REQUIRED)
include(FetchContent)
FetchContent_Declare(minhook
    GIT_REPOSITORY https://github.com/TsudaKageyu/minhook.git
    GIT_TAG c3fcafdc10146beb5919319d0683e44e3c30d537)
FetchContent_MakeAvailable(minhook)
add_library(scorebug_preview SHARED scorebug_preview.cpp scorebug_elements.cpp
    match_rules.cpp legacy_transfers.cpp legacy_recruiting.cpp
    portal_save.cpp portal_store.cpp portal_prospect.cpp portal_signing.cpp)
target_include_directories(scorebug_preview PRIVATE ../../sdk/include ../../port/third_party
    "${SCOREBUG_GENERATED_DIR}")
target_compile_features(scorebug_preview PRIVATE cxx_std_23)
target_compile_definitions(scorebug_preview PRIVATE NOMINMAX WIN32_LEAN_AND_MEAN
    SCOREBUG_EXECUTABLE_SHA256="${SCOREBUG_EXECUTABLE_SHA256}")
target_link_libraries(scorebug_preview PRIVATE rex::runtime minhook bcrypt)
set_target_properties(scorebug_preview PROPERTIES OUTPUT_NAME "ch2k8-gameplay-mods")
