# Fixed portals for the Frontier 3767371 client

The [native companion](../../src/frontier3767371/PortalModule.cpp) reuses [FixedPortal.h](../../src/FixedPortal.h) alongside the shipped Frontier `_destiny.pyd`. The Frontier source revision `424300e` was unavailable in this checkout. The public Destiny module has a different stream reader and flight controls. Leave it out of the Windows stage.

## Rebuild and verify

Use PowerShell 7 from the server project, with the [Release toolchain](../../../build/frontier-3767371/README.md), [Trinity package](../../../build/frontier-3767371/portal/README.md) and normal Windows stage prepared. Close the staged client before patching. The standalone command leaves certificates, the source installation and the resource cache alone.

```powershell
$py = "$env:USERPROFILE\AppData\Local\Programs\Python\Python312\python.exe"
$destiny = (Resolve-Path '..\destiny_exp001_mergehere').Path
$stage = (Resolve-Path '.\_local\frontier-windows-stage\3767371').Path
$patch = '.\tools\frontier-client\patch_3767371_portals.py'
pwsh -NoProfile -File "$destiny\tools\frontier3767371\build.ps1"
if ($LASTEXITCODE) { throw 'Native build failed' }
& $py -B $patch apply --staged-root $stage
if ($LASTEXITCODE) { throw 'Portal staging failed' }
& $py -I -B "$destiny\tests\frontier3767371\verify_staged.py" --stage $stage
if ($LASTEXITCODE) { throw 'Portal validation failed' }
```

For a fresh stage use [StageFrontierClient.ps1](../../../3767371custom3_portals/StageFrontierClient.ps1) with `-Portals`. The [server README](../../../3767371custom3_portals/README.md#optional-3767371-portal-client-on-windows) describes the arguments. To verify or remove just the overlay, run one of these commands with the same variables.

```powershell
& $py -B $patch check --staged-root $stage
& $py -B $patch restore --staged-root $stage
```

## Activation and ownership

Pairs start disabled. The [installed adapter](../../../3767371custom3_portals/tools/frontier-client/portal_3767371_adapter.py) adds four methods to Michelle's decorated `Park`. The raw Blue type and the stock DLL exports remain unchanged. Use a controlled local test park with one free ship. In this example the two disks face +Z and the radius is 10 meters. Use absolute coordinates. The renderer requires perspective, no TAA, no active upscaling and no debug visualization.

```python
if not park.ConfigureFixedPortalPair(ship_id, 0., 0., 0., 100., 0., 60., 10.):
    raise ValueError("Portal pair rejected")
pair = park.GetFixedPortalPair()
# After a timer tick, query with a FILETIME in the completed tick.
traversal = park.GetFixedPortalTraversal(ship_id, park.time)
# On teardown
park.ClearFixedPortalPair()
```

The [Python integration](../../python/frontier_portal.py) samples the active ship after the usual pre-tick input dispatch. Stock Destiny integrates the tick. Before the client stores its history, the companion checks for a crossing along a cubic Hermite curve fitted to the measured endpoints and velocities. It uses the experimental inset, direction and half-turn rules, tests the rim, and sweeps the two sides separately against stationary spheres. Accepted crossings map the stock end pose, linear and angular velocity and GOTO target through public setters. The traversal query reports the estimated side for the supplied simulation time. The adapter synchronizes attached Trinity drivers and clears stale pairs on removal, full state replacement and release.

The traversal scope is one free massive STOP or GOTO sphere. Manual flight, multiple free balls, complex collision shapes, replay synchronization and uncertain contacts keep stock motion. An obstructed exit sweep cancels the whole crossing. This differs from the original prototype's partial travel to a solid beyond the exit. The companion cannot replace the native sub-tick animation curves. It leaves Frontier's navigation, timekeeping, stream layout and state serialization in the shipped module.

The local solver above is retained for isolated tests. In the staged game, the [EveJS integration](../../../3767371custom3_portals/docs/FRONTIER_PORTALS.md) negotiates version 1 on the current Park. With a server pair installed, the client skips local traversal and applies each accepted exit motion at the synchronized Destiny stamp. The pair drives the attached Trinity scene. Clearing it restores the driver settings. The offline authority tests exercise the stock Python dispatcher with test doubles. Live network timing, visual interpolation and flight remain unverified.

Run `py -3.12 -I -B tests/frontier3767371/test_authority.py` from the Destiny checkout for the offline authority tests. The earlier native host results below cover local traversal only.

## Validation on December 6, 2026

[Combined reports](../../build/frontier3767371/validation/summary.json) and per-backend evidence are generated locally by [verify_staged.py](../../tests/frontier3767371/verify_staged.py). Both [DX11](../../build/frontier3767371/validation/dx11.json) and [DX12](../../build/frontier3767371/validation/dx12.json) passed on the RTX 5090. Each isolated interpreter host verified the staged module paths, loaded the adapter bytecode from the installed archive and used a Blue Ballpark subclass with minimal Michelle and render-job lifecycle methods. The checks do not launch all game services.

- Both EveJS packets decoded to the intended IDs at offsets 141 and 228. Each 476-byte input round-tripped exactly after normalizing the AddBalls kind to the full-state writer's kind. The probe sets Frontier's dynamic orientation and individual warp-factor flags before the first read.
- All nine flight commands matched stock with the hooks disabled. State restoration and replay produced identical per-tick serialized hashes. Rotation samples allow absolute rounding error of 1e-7 per component on replay.
- Thirteen crossing and fallback cases passed on each backend, including reverse travel, GOTO, manual controls, blocked exits and stale ticks. A 50 ms Blue timer produced exactly one crossing on tick 9. The position changed from (1, 0.5, −0.696924) to (99, 0.5, 60.696924) and Z velocity reversed.
- Both hardware renderers showed a 132-pixel destination marker when the park configured a pair. Clearing it restored the original raw frame. Compare [off](../../build/frontier3767371/validation/dx12-off.png) and [on](../../build/frontier3767371/validation/dx12-on.png).
