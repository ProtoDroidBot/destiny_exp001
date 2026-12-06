# Destiny
> Core game world simulation engine for popular spaceship based MMO Eve Online.

For the staged Frontier 3767371 client, use the [x64 Release portal companion](tools/frontier3767371/README.md). It preserves the shipped Frontier movement and packet reader. The CMake build below targets the separate public engine.
 
# How to build
The project is build using CMake.

## Configuring
Configuration is best managed using the presets included in the project. To see the list of available presets, run
the following from the project root:

`cmake --list-presets`

To configure your project with a given preset, run the following from the project root:

`cmake --preset [preset]`

This will build using the default generator as configured by the `CMAKE_GENERATOR` environment variable on the host
machine. The generator can also be explicitly provided during configuration:

`cmake -G [generator] --preset [preset]`

For typical use cases, we recommend the `Ninja Multi-Config` generator.

## Building
After configuration is complete, run the following:

`cmake --build [BUILD_DIRECTORY]`

## Fixed portal experiment

This workspace branch adds an opt-in link between two circular apertures in one ballpark. Use `park.ConfigureFixedPortalPair(ship.id, ax, ay, az, bx, by, bz, radius)` in the Destiny Python host. Both openings face +Z. A single free, massive spherical ship can traverse in STOP or GOTO mode. Call `park.ClearFixedPortalPair()` to disable it. See the [ballpark examples and assertions](python/destiny/test/ballpark/evolve/test_fixed_portal.py) and [native implementation](src/BallparkPortal.cpp).

The [standalone geometry tests](tests/portal) require CMake and a C++17 compiler. The Destiny test build also exercises both native collision settings through the Blue Python module. No renderer or cross-world transfer is included.

## 📄 License and Legal Notices

© 2026 CCP Games

This software is provided by CCP Games and does not include or distribute any third-party libraries or frameworks.

Core game world simulation engine for MMOs whose titles start with Eve. 

Trademark Notice: CCP Games is a trademark of CCP ehf.

This project is licensed under the [MIT License](LICENSE.md). Nothing in the [MIT License](LICENSE.md) grants any rights to CCP Games' trademarks or game content.
