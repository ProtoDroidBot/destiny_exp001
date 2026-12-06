// CPython companion to the original Frontier Destiny module. No Blue object
// layout, private vtable, wire format or second simulation is linked here.
#define PY_SSIZE_T_CLEAN
#include <Python.h>
#include "../FixedPortal.h"
#include <algorithm>
#include <cmath>

namespace {
using namespace fixed_portal;
Vec3 add(Vec3 a, Vec3 b) { return {a.x+b.x,a.y+b.y,a.z+b.z}; }
Vec3 sub(Vec3 a, Vec3 b) { return {a.x-b.x,a.y-b.y,a.z-b.z}; }
Vec3 mul(Vec3 a, double t) { return {a.x*t,a.y*t,a.z*t}; }
double length(Vec3 a) { return std::hypot(a.x,a.y,a.z); }

// Use stock tick endpoints and derivatives. Work relative to the first
// sample to retain precision in solar-system coordinates.
struct Curve {
    Vec3 start, a, b, c;
    double dt;
    Sample operator()(double t) const {
        double u = t/dt;
        return {add(start,mul(add(c,mul(add(b,mul(a,u)),u)),u)),
                mul(add(c,mul(add(mul(b,2),mul(a,3*u)),u)),1/dt)};
    }
};

// The cubic Bezier control polygon encloses the entire sub-arc. Bound it
// by a ball around its midpoint, subdividing only uncertain intervals.
// Contacts and unresolved grazes both decline the crossing.
template<class Clearance>
bool clearArc(const Curve& path, double lo, double hi, const Clearance& clearance, int& budget) {
    const auto l = path(lo), r = path(hi);
    const double mid = (lo+hi)*0.5, h = (hi-lo)/3;
    const Vec3 p = path(mid).position;
    double bound = std::max({length(sub(l.position,p)),length(sub(r.position,p)),
        length(add(sub(l.position,p),mul(l.velocity,h))),
        length(sub(sub(r.position,p),mul(r.velocity,h)))});
    const double distance = clearance(p);
    if (distance > bound) return true;
    if (!(distance > 0) || --budget <= 0 || hi-lo <= 1e-8) return false;
    return clearArc(path,lo,mid,clearance,budget) && clearArc(path,mid,hi,clearance,budget);
}

bool pairFrom(PyObject* tuple, Pair& p) {
    return PyArg_ParseTuple(tuple,"(ddd)(ddd)d",&p.a.x,&p.a.y,&p.a.z,
        &p.b.x,&p.b.y,&p.b.z,&p.radius) != 0;
}
PyObject* valid(PyObject*, PyObject* args) {
    Pair p;
    if (!pairFrom(args,p)) return nullptr;
    return PyBool_FromLong(IsValid(p) && std::isfinite(float(p.radius)) && float(p.radius)>0);
}

PyObject* trace(PyObject*, PyObject* args) {
    Pair p;
    Vec3 x, v, y, w;
    double radius, dt;
    PyObject *pair, *solids;
    if (!PyArg_ParseTuple(args, "O!dd(ddd)(ddd)(ddd)(ddd)O!:trace", &PyTuple_Type, &pair,
        &radius,&dt,&x.x,&x.y,&x.z,&v.x,&v.y,&v.z,&y.x,&y.y,&y.z,&w.x,&w.y,&w.z,
        &PyTuple_Type,&solids) || !pairFrom(pair,p)) return nullptr;
    if (!IsValid(p) || !std::isfinite(dt) || !(dt>0) || !std::isfinite(radius) ||
        radius<0 || !IsFinite(x) || !IsFinite(y) || !IsFinite(v) || !IsFinite(w)) Py_RETURN_NONE;
    const auto d = sub(y,x), c = mul(v,dt), end = mul(w,dt);
    const Curve path{x,sub(add(c,end),mul(d,2)),sub(sub(mul(d,3),mul(c,2)),end),c,dt};
    // FindCrossing permits one reversal. Split at the velocity extremum
    // so each interval satisfies that precondition, even for a cubic.
    const double split = path.a.z == 0 ? dt : -dt*path.b.z/(3*path.a.z);
    const double cut = split>0 && split<dt ? split : dt;
    Hit hit{};
    if (!FindCrossing(p,radius,cut,path,hit)) {
        if (cut==dt || !FindCrossing(p,radius,dt-cut,
            [&](double t){return path(cut+t);},hit)) Py_RETURN_NONE;
        hit.seconds += cut;
    }
    const Vec3 center = hit.entrance ? p.b : p.a;
    int budget = 512;
    if (!clearArc(path,0,dt,[&](Vec3 q) {
        Vec3 r = sub(q,center);
        return std::hypot(std::hypot(r.x,r.y)-p.radius,r.z)-radius;
    },budget)) Py_RETURN_NONE;
    // A different ball's bounding sphere is deliberately conservative.
    // Test two independent sweeps, never the empty gap between the ends.
    for (Py_ssize_t i=0; i<PyTuple_GET_SIZE(solids); ++i) {
        Vec3 obstacle;
        double size;
        if (!PyArg_ParseTuple(PyTuple_GET_ITEM(solids,i),"dddd",&obstacle.x,&obstacle.y,&obstacle.z,&size))
            return nullptr;
        if (!IsFinite(obstacle) || !std::isfinite(size) || size<0) Py_RETURN_NONE;
        budget = 256;
        if (!clearArc(path,0,hit.seconds,[&](Vec3 q){return length(sub(q,obstacle))-radius-size;},budget)
            || !clearArc(path,hit.seconds,dt,[&](Vec3 q){
                return length(sub(MapPoint(p,hit.entrance,q),obstacle))-radius-size;
            },budget)) Py_RETURN_NONE;
    }
    const Vec3 out = MapPoint(p,hit.entrance,y), vel = MapVector(w);
    if (!IsFinite(out)) Py_RETURN_NONE;
    return Py_BuildValue("(id(ddd)(ddd))",hit.entrance,hit.seconds/dt,
        out.x,out.y,out.z,vel.x,vel.y,vel.z);
}

PyMethodDef methods[] = {
    {"valid",valid,METH_VARARGS,"Validate two +Z apertures and their common radius."},
    {"trace",trace,METH_VARARGS,"Trace one stock subwarp tick through the pair, or return None."},
    {nullptr,nullptr,0,nullptr}
};
PyModuleDef module = {PyModuleDef_HEAD_INIT,"_frontier_portal",nullptr,-1,methods};
}
PyMODINIT_FUNC PyInit__frontier_portal() { return PyModule_Create(&module); }
