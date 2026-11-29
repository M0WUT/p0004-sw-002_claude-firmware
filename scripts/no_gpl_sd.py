"""PlatformIO pre-script: leave STM32SD's SD.cpp out of the build.

SD.cpp is GPL-3.0 (from SparkFun's SD library), which would then cover the whole
firmware. Only STM32SD's BSD-3-Clause parts are used (issue #47).
"""

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:  # SCons provides Import() when PlatformIO runs this script

    def Import(*names: str) -> None: ...


Import("env")
env: Any = globals()["env"]  # put there by Import("env")

env.AddBuildMiddleware(lambda env, node: None, "*STM32SD*SD.cpp")
