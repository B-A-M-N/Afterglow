# Afterglow overlay — build system.
#
# Two targets, deliberately separate:
#
#   ag_core_tests   the portable core and its deterministic tests. Builds and
#                   runs on the Linux development host with no OpenVR, no CEF
#                   and no headset.
#
#   afterglow       the real Windows overlay: OpenVR + D3D11 + CEF. Only
#                   configured when all three dependencies are present, and it
#                   fails with an actionable message when they are not, rather
#                   than producing a stub that looks like it works.
cmake_minimum_required(VERSION 3.16)
project(AfterglowOverlay LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)

option(AG_BUILD_OVERLAY "Build the Windows SteamVR overlay" ON)

# ---- portable core --------------------------------------------------------

add_library(ag_core INTERFACE)
target_include_directories(ag_core INTERFACE ${CMAKE_CURRENT_SOURCE_DIR}/src/core)

enable_testing()

add_executable(ag_core_tests tests/test_core.cpp)
target_link_libraries(ag_core_tests PRIVATE ag_core)
target_compile_options(ag_core_tests PRIVATE
    $<$<CXX_COMPILER_ID:GNU,Clang>:-Wall -Wextra>)
add_test(NAME core COMMAND ag_core_tests)

# ---- the real overlay -----------------------------------------------------

if(AG_BUILD_OVERLAY)
    if(NOT WIN32)
        message(STATUS
            "Afterglow: not on Windows. Skipping the overlay target; "
            "build ag_core_tests instead. The overlay needs the Windows "
            "OpenVR SDK, D3D11 and CEF, and cannot be produced here.")
    else()
        # OpenVR. Point OPENVR_SDK_DIR at the extracted OpenVR SDK, or install
        # it under C:/OpenVR.
        if(NOT OPENVR_SDK_DIR)
            set(OPENVR_SDK_DIR "C:/OpenVR" CACHE PATH "OpenVR SDK root")
        endif()
        if(NOT EXISTS "${OPENVR_SDK_DIR}/headers/openvr.h")
            message(FATAL_ERROR
                "Afterglow: OpenVR SDK not found at '${OPENVR_SDK_DIR}'.\n"
                "  Expected ${OPENVR_SDK_DIR}/headers/openvr.h\n"
                "  Set -DOPENVR_SDK_DIR=<path to the extracted OpenVR SDK>.")
        endif()

        # CEF. Point CEF_ROOT at the extracted cef_binary distribution.
        if(NOT CEF_ROOT)
            message(FATAL_ERROR
                "Afterglow: CEF_ROOT is not set.\n"
                "  The overlay renders the real Afterglow.html through an "
                "off-screen CEF browser. Set -DCEF_ROOT=<cef_binary dir> "
                "for the matching Windows x64 release.")
        endif()
        if(NOT EXISTS "${CEF_ROOT}/include/cef_base.h")
            message(FATAL_ERROR
                "Afterglow: CEF_ROOT='${CEF_ROOT}' does not look like a CEF "
                "binary distribution (missing include/cef_base.h).")
        endif()

        if(NOT MSVC OR NOT CMAKE_SIZEOF_VOID_P EQUAL 8)
            message(FATAL_ERROR "Use a Visual Studio x64 generator and matching CEF binaries")
        endif()
        set(CMAKE_CXX_STANDARD 20)
        list(APPEND CMAKE_MODULE_PATH "${CEF_ROOT}/cmake")
        set(USE_SANDBOX ON CACHE BOOL "Required for the browser" FORCE)
        find_package(CEF REQUIRED)
        add_subdirectory("${CEF_LIBCEF_DLL_WRAPPER_PATH}" libcef_dll_wrapper)
        ADD_LOGICAL_TARGET("libcef_lib" "${CEF_LIB_DEBUG}" "${CEF_LIB_RELEASE}")
        SET_CEF_TARGET_OUT_DIR()
        add_library(afterglow SHARED
            src/win/main.cpp
            src/win/OverlayApp.cpp
            src/win/OverlayApp.h
            src/win/CefPlayer.cpp
            src/win/CefPlayer.h
            src/win/D3D11Texture.cpp
            src/win/D3D11Texture.h
            src/win/SteamVRInput.cpp
            src/win/SteamVRInput.h
            src/win/MediaPicker.cpp
            src/win/MediaPicker.h)
        SET_LIBRARY_TARGET_PROPERTIES(afterglow)
        target_compile_features(afterglow PRIVATE cxx_std_20)
        target_include_directories(afterglow PRIVATE "${OPENVR_SDK_DIR}/headers" "${CEF_ROOT}")
        target_compile_definitions(afterglow PRIVATE UNICODE _UNICODE NOMINMAX WIN32_LEAN_AND_MEAN)
        target_compile_options(afterglow PRIVATE /EHsc /WX-)
        target_link_libraries(afterglow PRIVATE ag_core libcef_lib libcef_dll_wrapper
            ${CEF_STANDARD_LIBS} "${OPENVR_SDK_DIR}/lib/win64/openvr_api.lib"
            d3d11 dxgi dxguid windowscodecs comdlg32)
        COPY_SINGLE_FILE(afterglow "${CEF_BINARY_DIR}/bootstrap.exe" "${CEF_TARGET_OUT_DIR}/afterglow.exe")
        COPY_FILES(afterglow "${CEF_BINARY_FILES}" "${CEF_BINARY_DIR}" "${CEF_TARGET_OUT_DIR}")
        COPY_FILES(afterglow "${CEF_RESOURCE_FILES}" "${CEF_RESOURCE_DIR}" "${CEF_TARGET_OUT_DIR}")
        COPY_SINGLE_FILE(afterglow "${OPENVR_SDK_DIR}/bin/win64/openvr_api.dll" "${CEF_TARGET_OUT_DIR}/openvr_api.dll")
        COPY_SINGLE_FILE(afterglow "${CMAKE_CURRENT_SOURCE_DIR}/../Afterglow.html" "${CEF_TARGET_OUT_DIR}/Afterglow.html")
        add_custom_command(TARGET afterglow POST_BUILD COMMAND ${CMAKE_COMMAND} -E make_directory "$<TARGET_FILE_DIR:afterglow>/Media")
        COPY_SINGLE_FILE(afterglow "${CEF_ROOT}/LICENSE.txt" "${CEF_TARGET_OUT_DIR}/CEF-LICENSE.txt")
        COPY_SINGLE_FILE(afterglow "${OPENVR_SDK_DIR}/LICENSE" "${CEF_TARGET_OUT_DIR}/OpenVR-LICENSE.txt")
        COPY_SINGLE_FILE(afterglow "${CMAKE_CURRENT_SOURCE_DIR}/../LICENSE.txt" "${CEF_TARGET_OUT_DIR}/LICENSE.txt")
        SET_LPAC_ACLS(afterglow)
        set_target_properties(afterglow PROPERTIES VS_DEBUGGER_COMMAND "$<TARGET_FILE_DIR:afterglow>/afterglow.exe")
    endif()
endif()
