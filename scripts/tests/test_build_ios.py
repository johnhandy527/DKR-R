"""Check that the iOS entrypoint selects matching prepared build inputs."""

import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
PREPARED_INPUTS = ROOT / "runtime-recomp/cmake/PreparedInputs.cmake"
HOST_SHADERS = ROOT / "runtime-recomp/cmake/ios/HostShaders.cmake"
IOS_PLATFORM = ROOT / "runtime-recomp/cmake/iOSPlatform.cmake"


@unittest.skipUnless(os.name == "posix" and shutil.which("cmake"), "POSIX and CMake required")
class IOSBuildInputsTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.tools = self.root / "tools"
        self.tools.mkdir()
        (self.root / "scripts/lib").mkdir(parents=True)
        shutil.copy2(ROOT / "scripts/build-ios.sh", self.root / "scripts/build-ios.sh")
        shutil.copy2(ROOT / "scripts/lib/apple-build.sh", self.root / "scripts/lib/apple-build.sh")
        (self.root / "VERSION").write_text("1.0.18\n")
        (self.root / "extern/sdl2/.git").mkdir(parents=True)
        (self.root / "runtime-recomp").mkdir()
        for name in ("xcrun", "codesign", "xcodebuild", "git", "ninja", "python3"):
            self.executable(self.tools / name, "exit 0")
        self.executable(self.tools / "uname", "echo Darwin")
        self.trace = self.root / "cmake-args"
        self.executable(
            self.tools / "cmake",
            'if [ "$1" = "-S" ] && [ "$2" = "$DKR_TEST_ROOT/runtime-recomp" ]; then\n'
            '  printf "%s\\n" "$@" > "$DKR_TEST_TRACE"\n'
            "fi\nexit 0",
        )
        for name in ("file_to_c", "spirv_cross_msl"):
            self.executable(self.root / "build/ios-host-tools" / name, "exit 0")
        host_zlib = self.root / "host zlib/libz.dylib"
        host_zlib.parent.mkdir()
        host_zlib.touch()
        self.env = os.environ.copy()
        for name in ("DKR_IOS_V77_GENERATED_SOURCE", "DKR_IOS_V80_GENERATED_SOURCE", "DKR_IOS_BUILD_DIR"):
            self.env.pop(name, None)
        self.env.update(
            PATH=f"{self.tools}{os.pathsep}{os.environ['PATH']}",
            DKR_TEST_ROOT=str(self.root),
            DKR_TEST_TRACE=str(self.trace),
            DKR_MACOS_LOCK_ENTRY=str(self.root / "scripts/build-ios.sh"),
            CMAKE_BUILD_PARALLEL_LEVEL="1",
            DKR_IOS_HOST_ZLIB_LIBRARY=str(host_zlib),
        )

    @staticmethod
    def executable(path, body):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("#!/bin/sh\n" + body + "\n")
        path.chmod(0o755)

    def bundle(self, path):
        for revision in (77, 80):
            (path / f"generated-v{revision}").mkdir(parents=True)
            (path / f"v{revision}.toml").write_text("# test policy\n")
        (path / "prepared.json").write_text("{}\n")
        return path

    def invoke(self):
        result = subprocess.run(
            ["bash", str(self.root / "scripts/build-ios.sh")],
            cwd=self.root,
            env=self.env,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        return dict(line[2:].split("=", 1) for line in self.trace.read_text().splitlines() if line.startswith("-D"))

    def prepared_cache(self, definitions):
        source = self.root / "cmake-probe"
        source.mkdir(exist_ok=True)
        (source / "CMakeLists.txt").write_text(
            "cmake_minimum_required(VERSION 3.20)\nproject(prepared_probe NONE)\n"
            f'set(DKRPORT_ROOT "{self.root.as_posix()}")\nset(DKR_RUNTIME_BUILD_GENERATED ON)\n'
            f'include("{PREPARED_INPUTS.as_posix()}")\n'
        )
        result = subprocess.run(
            [
                shutil.which("cmake"),
                "-S",
                str(source),
                "-B",
                str(self.root / "cmake-cache"),
                *[f"-D{key}={value}" for key, value in definitions.items() if key.startswith("DKR_")],
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        return (self.root / "cmake-cache/CMakeCache.txt").read_text()

    def test_defaults_use_prepared_payloads_policies_and_matching_kernels(self):
        bundle = self.bundle(self.root / "build/prepared")
        for revision in (77, 80):
            raw = self.root / f"build/generated/v{revision}"
            (raw / "RecompiledFuncs").mkdir(parents=True)
            (raw / f"dkr.us.v{revision}.toml").write_text("# raw policy\n")
        args = self.invoke()
        for revision in (77, 80):
            self.assertEqual(args[f"DKR_GENERATED_SOURCE_V{revision}"], str(bundle / f"generated-v{revision}"))
            self.assertEqual(args[f"DKR_CODE_POLICY_V{revision}"], str(bundle / f"v{revision}.toml"))
        cache = self.prepared_cache(args)
        self.assertIn(f"DKR_CAMERA_KERNEL_V77:PATH={bundle}/camera-kernel-v77", cache)
        self.assertIn(f"DKR_EXPERIMENTAL_OWNED_GENERATED:PATH={bundle}/owned-v77", cache)

    def test_external_prepared_bundle_keeps_its_own_inputs(self):
        self.bundle(self.root / "build/prepared")
        bundle = self.bundle(self.root / "build/alternate bundle")
        for revision in (77, 80):
            self.env[f"DKR_IOS_V{revision}_GENERATED_SOURCE"] = str(bundle / f"generated-v{revision}")
        args = self.invoke()
        self.assertEqual(args["DKR_PREPARED_DIR"], str(bundle))
        cache = self.prepared_cache(args)
        self.assertIn(f"DKR_CAMERA_KERNEL_V80:PATH={bundle}/camera-kernel-v80", cache)
        self.assertIn(f"DKR_EXPERIMENTAL_OWNED_GENERATED:PATH={bundle}/owned-v77", cache)

    def test_foreign_payloads_do_not_inherit_unrelated_prepared_kernels(self):
        bundle = self.bundle(self.root / "build/prepared")
        for revision in (77, 80):
            parent = self.root / f"build/generated/v{revision}"
            (parent / "RecompiledFuncs").mkdir(parents=True)
            (parent / f"dkr.us.v{revision}.toml").write_text("# test policy\n")
            self.env[f"DKR_IOS_V{revision}_GENERATED_SOURCE"] = str(parent / "RecompiledFuncs")
        args = self.invoke()
        self.assertEqual(args["DKR_PREPARED_DIR"], str(bundle))
        self.assertEqual(args["DKR_CODE_POLICY_V77"], str(self.root / "build/generated/v77/dkr.us.v77.toml"))
        cache = self.prepared_cache(args)
        self.assertNotIn(f"{bundle}/camera-kernel-v77", cache)
        self.assertNotIn(f"{bundle}/owned-v77", cache)

    def test_host_shader_command_uses_host_architecture_and_zlib(self):
        probe = self.root / "host-shader-probe.cmake"
        probe.write_text(
            "set(IOS TRUE)\n"
            f'set(DKR_RT64_SOURCE "{self.root.as_posix()}/rt64")\n'
            f'set(DKR_IOS_HOST_ZLIB_LIBRARY "{(self.root / "host zlib/libz.dylib").as_posix()}")\n'
            "function(select_shader)\n"
            f'  include("{HOST_SHADERS.as_posix()}")\n'
            "endfunction()\nselect_shader()\n"
            'list(JOIN DXC "|" command)\n'
            'file(WRITE "${OUTPUT}" "${command}")\n'
        )
        for host, expected in (("x86_64", "x64"), ("arm64", "arm64")):
            output = self.root / f"shader-command-{host}"
            subprocess.run(
                [
                    shutil.which("cmake"),
                    f"-DCMAKE_HOST_SYSTEM_PROCESSOR={host}",
                    f"-DOUTPUT={output}",
                    "-P",
                    str(probe),
                ],
                check=True,
                capture_output=True,
                text=True,
            )
            command = output.read_text()
            self.assertIn(f"rt64/src/contrib/dxc/lib/{expected}:{self.root}/host zlib", command)
            self.assertIn(f"rt64/src/contrib/dxc/bin/{expected}/dxc-macos", command)

    def test_host_shader_hook_runs_from_a_child_project(self):
        source = self.root / "shader source"
        (source / "plume").mkdir(parents=True)
        rt64 = self.root / "rt64"
        compiler = rt64 / "src/contrib/dxc/bin/x64/dxc-macos"
        self.executable(compiler, 'printf "%s" "$DYLD_LIBRARY_PATH" > "$DKR_TEST_TRACE"')
        (source / "CMakeLists.txt").write_text(
            "cmake_minimum_required(VERSION 3.20)\nproject(rt64 NONE)\n"
            'set(CMAKE_HOST_SYSTEM_PROCESSOR "x86_64")\n'
            "set(IOS TRUE)\n"
            f'set(DKR_RT64_SOURCE "{rt64.as_posix()}")\n'
            f'set(DKR_IOS_HOST_ZLIB_LIBRARY "{(self.root / "host zlib/libz.dylib").as_posix()}")\n'
            f'set(CMAKE_PROJECT_plume_INCLUDE "{HOST_SHADERS.as_posix()}")\n'
            'add_subdirectory("plume")\n'
            "add_custom_target(shader_probe ALL COMMAND ${DXC} VERBATIM)\n"
        )
        (source / "plume/CMakeLists.txt").write_text("project(plume NONE)\n")
        build = self.root / "shader build"
        for command in (["-S", str(source), "-B", str(build)], ["--build", str(build)]):
            subprocess.run([shutil.which("cmake"), *command], check=True, env=self.env, capture_output=True, text=True)
        self.assertEqual(
            self.trace.read_text(),
            f"{rt64}/src/contrib/dxc/lib/x64:{self.root}/host zlib",
        )

    @unittest.skipUnless(shutil.which("cc"), "C compiler required")
    def test_app_target_compiles_with_the_configured_release_identity(self):
        source = self.root / "app version probe"
        source.mkdir()
        platform_sources = IOS_PLATFORM.parent.parent / "src/ios"
        sdl = self.root / "dependencies/sdl2"
        sdl.mkdir(parents=True)
        (sdl / "CMakeLists.txt").write_text(
            "add_library(SDL2::SDL2 INTERFACE IMPORTED GLOBAL)\nadd_library(SDL2::SDL2main INTERFACE IMPORTED GLOBAL)\n"
        )
        (source / "version.c").write_text('const char *identity = "arm64 " DKR_RELEASE_VERSION;\n')
        (source / "CMakeLists.txt").write_text(
            "cmake_minimum_required(VERSION 3.20)\nproject(ios_app_probe C)\n"
            "set(IOS TRUE)\nset(DKR_RUNTIME_BUILD_RT64 OFF)\n"
            'set(DKR_RELEASE_VERSION "1.0.18")\nset(DKR_RELEASE_VERSION_NUMERIC "1.0.18")\n'
            f'set(DKRPORT_ROOT "{ROOT.as_posix()}")\nset(DKR_DEPENDENCIES_DIR "{sdl.parent.as_posix()}")\n'
            f'include("{IOS_PLATFORM.as_posix()}")\n'
            f'set_source_files_properties("{platform_sources.as_posix()}/ios_platform.mm" '
            f'"{platform_sources.as_posix()}/ios_metal_layer.mm" PROPERTIES HEADER_FILE_ONLY TRUE)\n'
            "add_library(app STATIC version.c)\ndkr_ios_finish(app)\n"
        )
        build = self.root / "app version build"
        for command in (["-S", str(source), "-B", str(build)], ["--build", str(build)]):
            subprocess.run([shutil.which("cmake"), *command], check=True, capture_output=True, text=True)
        self.assertIn(b"arm64 1.0.18", (build / "libDKR-R.a").read_bytes())


if __name__ == "__main__":
    unittest.main()
