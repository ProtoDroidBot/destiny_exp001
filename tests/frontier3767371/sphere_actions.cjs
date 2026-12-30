// Build one deterministic pilot update using the production EveJS solver and
// Frontier marshal. The native worker does not need to load Node or EveJS.
const path = require("node:path");
const src = path.resolve(__dirname, "../../../3767371custom3_portals/server/src");
const api = require(path.join(src, "space/destiny/simulation/portalAuthority.js"));
const {marshalEncode, marshalDecode} = require(path.join(src, "network/tcp/utils/marshal.js"));
const v = (x,y,z) => ({x,y,z});
const session = {compatibilityProfile:'frontier', socket:{}, _space:{systemID:1, initialStateSent:true}};
// The ship crosses the 9 m shell at (3,6,6). Neither endpoint crosses z=0.
const ship = {session, itemID:23, systemID:1, kind:'ship', mode:'STOP', radius:2, mass:50000,
              position:v(5,10,9), velocity:v(-4,-8,-6), direction:v(0,0,1), angularVelocity:v(.09,-.18,.27)};
const actions = [];
let nextEntityID = 24;
const scene = {
  systemID:1, dynamicEntities:new Map([[23,ship]]), staticEntities:[],
  getMovementStamp:()=>1, getShipEntityForSession:()=>ship, broadcastMovementUpdates(){},
  allocateRuntimeEntityID:()=>nextEntityID++,
  spawnDynamicEntity(entity) {
    this.dynamicEntities.set(entity.itemID,entity);
    return {success:true};
  },
  removeDynamicEntity(itemID) {
    return {success:this.dynamicEntities.delete(itemID)};
  },
  sendDestinyUpdates(owner, updates) {
    for (const {payload} of updates) {
      const [action,args] = marshalDecode(marshalEncode(payload,session),session);
      actions.push([action.toString(),args]);
    }
    return 1;
  }
};
if (!api.enable(scene,session,2,3767371) ||
    !api.configure(scene,session,{shape:'sphere',a:v(0,0,0),b:v(100,200,300),radius:9}))
  throw Error('Server rejected sphere fixture');
const start = api.begin(scene,ship), position = ship.position;
ship.position = v(1,2,3);
const event = api.crossing(scene,ship,start,position,1);
if (!event) throw Error('Server missed oblique sphere crossing');
Object.assign(ship,event.hit.motion);
api.commit(event,1000);
api.clear(scene,session);
console.log('SPHERE_ACTIONS='+JSON.stringify(actions));
