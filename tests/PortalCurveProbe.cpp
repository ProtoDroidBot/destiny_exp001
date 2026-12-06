// Test-host bridge. The Destiny module and its Blue API do not depend on it.
#define BLUE_OVERRIDE_VECTOR_TYPES 1
#include <CcpMath.h>
#include <BlueExposure.h>
#include <Blue.h>
#include <IBlueOS.h>
#include <ITriFunction.h>

const char* g_moduleName = "destiny_portal_probe";

namespace
{
PyObject* Tick(PyObject*, PyObject* args)
{
    PyObject* park = nullptr;
    long long time = 0;
    if (!PyArg_ParseTuple(args, "OL:tick", &park, &time))
        return nullptr;
    auto* ticker = dynamic_cast<IBlueEvents*>(BlueUnwrapObjectFromPython(park));
    if (!ticker)
        return PyErr_Format(PyExc_TypeError, "Expected a ballpark with a native tick handler");
    ticker->OnTick(Be::Time(time), Be::Time(time), nullptr);
    Py_RETURN_NONE;
}

PyObject* Sample(PyObject*, PyObject* args)
{
    PyObject* ball = nullptr;
    long long time = 0;
    if (!PyArg_ParseTuple(args, "OL:sample", &ball, &time))
        return nullptr;
    auto* object = BlueUnwrapObjectFromPython(ball);
    auto* posCurve = dynamic_cast<ITriVectorFunction*>(object);
    auto* rotCurve = dynamic_cast<ITriQuaternionFunction*>(object);
    if (!posCurve || !rotCurve)
        return PyErr_Format(PyExc_TypeError, "Expected a client ball with native position and rotation curves");
    Vector3 p;
    Quaternion q;
    posCurve->GetValueAt(&p, Be::Time(time));
    rotCurve->GetValueAt(&q, Be::Time(time));
    return Py_BuildValue("((ddd)(dddd))", double(p.x), double(p.y), double(p.z),
                         double(q.x), double(q.y), double(q.z), double(q.w));
}

PyMethodDef methods[] = {
    {"tick", Tick, METH_VARARGS, "Advance the native ballpark clock to an explicit timestamp."},
    {"sample", Sample, METH_VARARGS, "Sample the two native client curves at an explicit timestamp."},
    {nullptr, nullptr, 0, nullptr}
};
PyModuleDef module = {PyModuleDef_HEAD_INIT, "_destiny_portal_probe", nullptr, -1, methods};
}

PyMODINIT_FUNC PyInit__destiny_portal_probe()
{
    return PyModule_Create(&module);
}
