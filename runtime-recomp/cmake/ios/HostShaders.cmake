# Plume is an RT64 child. Select the macOS host compiler and its host zlib,
# rather than the iPhone SDK's zlib, for RT64's shader build commands.
if(IOS)
    if(CMAKE_HOST_SYSTEM_PROCESSOR MATCHES "^(x86_64|amd64|AMD64)$")
        set(dkr_dxc_arch x64)
    elseif(CMAKE_HOST_SYSTEM_PROCESSOR MATCHES "^(arm64|aarch64)$")
        set(dkr_dxc_arch arm64)
    else()
        message(FATAL_ERROR "Unsupported macOS host architecture for iOS shader compilation.")
    endif()
    if(NOT EXISTS "${DKR_IOS_HOST_ZLIB_LIBRARY}")
        message(FATAL_ERROR "Set DKR_IOS_HOST_ZLIB_LIBRARY to a macOS zlib dylib for the shader compiler.")
    endif()
    get_filename_component(dkr_zlib_dir "${DKR_IOS_HOST_ZLIB_LIBRARY}" DIRECTORY)
    set(DXC
        "${CMAKE_COMMAND}"
        -E
        env
        "DYLD_LIBRARY_PATH=${DKR_RT64_SOURCE}/src/contrib/dxc/lib/${dkr_dxc_arch}:${dkr_zlib_dir}"
        "${DKR_RT64_SOURCE}/src/contrib/dxc/bin/${dkr_dxc_arch}/dxc-macos"
        PARENT_SCOPE
    )
endif()
