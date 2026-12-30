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

The offline disk solver in the [Python integration](../../python/frontier_portal.py) samples the active ship after the usual pre-tick input dispatch. Stock Destiny integrates the tick. Before the client stores its history, the companion checks for a crossing along a cubic Hermite curve fitted to the measured endpoints and velocities. It uses the experimental inset, direction and half-turn rules, tests the rim, and sweeps the two sides separately against stationary spheres. Accepted crossings map the stock end pose, linear and angular velocity and GOTO target through public setters. The traversal query reports the estimated side for the supplied simulation time. The adapter synchronizes attached Trinity drivers and clears stale pairs on removal, full state replacement and release.

The traversal scope is one free massive STOP or GOTO sphere. Manual flight, multiple free balls, complex collision shapes, replay synchronization and uncertain contacts keep stock motion. An obstructed exit sweep cancels the whole crossing. This differs from the original prototype's partial travel to a solid beyond the exit. The companion cannot replace the native sub-tick animation curves. It leaves Frontier's navigation, timekeeping, stream layout and state serialization in the shipped module.

## Server-owned disks and spheres

In the staged game, the [EveJS integration](../../../3767371custom3_portals/docs/FRONTIER_PORTALS.md) requests version 2 on the current Park. If the server declines it, the client retries version 1 for disks only. The server supplies two absolute centers and a common radius in metres. A server pair disables the offline solver. Each accepted exit motion is applied at the synchronized Destiny stamp.

| Shape | Server action | Trinity method | Park queries |
| --- | --- | --- | --- |
| Disk | `SetFixedPortalPair` | `ConfigureFixedPortalPair` | `GetFixedPortalPair()`, `GetFixedPortalTraversal(shipID, sampleTime)` |
| Sphere | `SetSphericalPortalPair` | `ConfigureSphericalPortalPair` | `GetSphericalPortalPair()`, `GetSphericalPortalTraversal(shipID, sampleTime)` |

Both pair getters return `(shipID, a, b, radius)` for the matching shape and `None` otherwise. This keeps plane-based clipping and traversal code from treating a sphere as a disk. Spherical entry depends on the contact normal, so the server must include the mapped orientation and angular velocity in `ApplyFixedPortalCrossing`. A missing transform leaves the event sequence open for a complete retransmission. The server also maps the GOTO goal when applicable. Both shapes use `RemoveFixedPortalPair` to clear the pair and restore driver settings.

The offline authority tests exercise the stock Python dispatcher with test doubles. Live network timing, visual interpolation and flight require a game session.

Run `py -3.12 -I -B tests/frontier3767371/test_authority.py` from the Destiny checkout for the offline authority tests. The staged check also needs Node and a built EveJS server to produce the oblique crossing fixture. Pass `--skip-server` to check just the client and its renderers.

## Cross-system presentation

The build includes [the controller](../../python/frontier_system_portal.py) and [the input buffer](../../python/frontier_portal_input.py). Rebuild the companion and use the [linked-scene Trinity package](../../../build/frontier-3767371/portal/README.md#rendering-another-solar-system) before applying the overlay. A verified v1 overlay can upgrade in place and still restore the original files. Configure the [server policy](../../../3767371custom3_portals/docs/FRONTIER_PORTALS.md#cross-system-server-handoff) separately.

Run `py -3.12 -I -B -m unittest discover -s tests/frontier3767371 -p 'test*.py'` from the Destiny checkout. The [handoff tests](../../tests/frontier3767371/test_system_portal.py) replay the server fixture across two parks and check readiness, independent origins, the trailing eye, destination frame confirmation, timeout, reverse preparation and cleanup. The [control tests](../../tests/frontier3767371/test_portal_input.py) cover steering, thrust, STOP, coalescing and interrupted replay. They also execute the original input handlers when the 3767371 archive is available.

The controller keeps temporary ship copies on detached curves when a copyable hull is available. Their rotations use the source and destination poses. Detailed hull clipping, animated fittings, the live camera under network jitter and input latency still need in-game evaluation. The stock client retains responsibility for the destination park and authoritative ship.

## Ship splits on portal closure

The companion build compiles [the fragment shader](PortalSplit.fx) for DX11 and DX12. The v3 Windows overlay installs the six shader tiers and negotiates fixed portal capability 4, with the previous versions available as fallbacks. The overlay can update a verified v2 stage using its existing backup.

Each observer receives the authoritative capped pieces visible in their solar system. The client briefly draws each voxel surface with an orange cut face, then plays a stock explosion at that piece’s center of mass. A split ends the pilot’s portal camera transition and clears its buffered flight commands. The staged hardware probe checks both the cap and exterior colors without connecting to the game.

## Validation on December 6, 2026

[Combined reports](../../build/frontier3767371/validation/summary.json) and per-backend evidence are generated locally by [verify_staged.py](../../tests/frontier3767371/verify_staged.py). Both [DX11](../../build/frontier3767371/validation/dx11.json) and [DX12](../../build/frontier3767371/validation/dx12.json) passed on the RTX 5090. Each isolated interpreter host verified the staged module paths, loaded the adapter bytecode from the installed archive and used a Blue Ballpark subclass with minimal Michelle and render-job lifecycle methods. The checks do not launch all game services.

- Both EveJS packets decoded to the intended IDs at offsets 141 and 228. Each 476-byte input round-tripped exactly after normalizing the AddBalls kind to the full-state writer's kind. The probe sets Frontier's dynamic orientation and individual warp-factor flags before the first read.
- All nine flight commands matched stock with the hooks disabled. State restoration and replay produced identical per-tick serialized hashes. Rotation samples allow absolute rounding error of 1e-7 per component on replay.
- Thirteen crossing and fallback cases passed on each backend, including reverse travel, GOTO, manual controls, blocked exits and stale ticks. A 50 ms Blue timer produced exactly one crossing on tick 9. The position changed from (1, 0.5, −0.696924) to (99, 0.5, 60.696924) and Z velocity reversed.
- Both hardware renderers showed a 132-pixel destination marker when the park configured a pair. Clearing it restored the original raw frame. Compare [off](../../build/frontier3767371/validation/dx12-off.png) and [on](../../build/frontier3767371/validation/dx12-on.png).

### Spherical portal validation

The [fixture](../../tests/frontier3767371/sphere_actions.cjs) invokes the compiled EveJS authority, encodes and decodes the pilot messages using Frontier marshal and passes them to each hardware host. Both installed Parks applied the oblique crossing at half a tick and matched the expected position, velocity, quaternion and angular velocity. Missing and duplicate transforms left the ship unchanged.

With a 384 × 256 target on both renderers, the white destination marker occupied 100 pixels at the center for all six cardinal views. Moving it 4 m shifted its image 18 pixels to the left. With the same camera, changing the sphere radius from 3 to 4 to 6 m increased marker coverage from 64 to 100 to 324 pixels. A diagonal seam, a three-face corner, near-plane approach and foreground occlusion also passed. The nebula and starfield changed 24,616 sampled interior pixels and zero exterior pixels beyond the two-pixel tolerance. Clearing the pair restored the original image.

[DX11 sky](../../build/frontier3767371/validation/dx11-sphere-sky.png) · [DX12 sky](../../build/frontier3767371/validation/dx12-sphere-sky.png) · [Sky without portal](../../build/frontier3767371/validation/dx12-sphere-sky-off.png)
