// Fixed, same-ballpark portal prototype for a single subwarp ship.
#include "StdAfx.h"
#include "Ballpark.h"
#include "Settings.h"

#include <algorithm>
#include <cmath>
#include <limits>

namespace
{
using fixed_portal::Vec3;
Vec3 Coordinates(const Vector3d& p) { return {p.x, p.y, p.z}; }
Vector3d Vector(Vec3 p) { return Vector3d(p.x, p.y, p.z); }
Vector3d Turn(const Vector3d& p) { return Vector(fixed_portal::MapVector(Coordinates(p))); }

struct Motion { Vector3d p, v; };

// A center inside the inset disk can still skim its rim on an oblique approach.
// Bound the motion between samples by component speeds. Each velocity component
// is monotone during a constant-thrust drag segment. Unresolved grazes fail closed.
template<typename Sample>
bool ClearsRim(const Sample& sample, Vec3 center, double aperture, double hull,
               double lo, const Motion& a, double hi, const Motion& b, unsigned& budget)
{
	if (!budget) return false;
	--budget;
	const double half = (hi-lo)*0.5, mid = lo+half;
	const Motion m = sample(mid);
	const double radial = std::hypot(m.p.x-center.x, m.p.y-center.y);
	const double dr = std::abs(radial-aperture), dz = std::abs(m.p.z-center.z);
	if (!(std::hypot(dr, dz) > hull)) return false;
	const double dx = std::max(std::abs(a.v.x), std::abs(b.v.x));
	const double dy = std::max(std::abs(a.v.y), std::abs(b.v.y));
	const double vz = std::max(std::abs(a.v.z), std::abs(b.v.z));
	if (std::hypot(std::max(0.0, dr - std::hypot(dx,dy)*half),
	               std::max(0.0, dz - vz*half)) > hull)
		return true;
	if (half <= 1e-8 || mid == lo || mid == hi) return false;
	return ClearsRim(sample, center, aperture, hull, lo, a, mid, m, budget)
	    && ClearsRim(sample, center, aperture, hull, mid, m, hi, b, budget);
}

// The drag integrator has constant forcing on each side of the opening. Its velocity
// runs along the segment between its endpoint velocities. The path deviates from its
// chord by at most h * |v1-v0| / 4. Test that expanded chord before refining time.
template<typename Sample, typename Touches>
bool FirstSolid(const Sample& sample, const Touches& touches, double lo, const Motion& a,
                double hi, const Motion& b, unsigned depth, unsigned& budget, double& safeTime)
{
	const double padding = (hi-lo) * (b.v-a.v).Length() * 0.25;
	if (!touches(a.p, b.p, padding))
		return false;
	if (budget == 0 || depth == 0 || hi-lo <= 1e-8)
	{
		safeTime = lo; // Last safe bound. Never place the hull past the contact.
		return true;
	}
	const double mid = lo + (hi-lo)*0.5;
	const Motion m = sample(mid);
	--budget;
	return FirstSolid(sample, touches, lo, a, mid, m, depth-1, budget, safeTime)
	    || FirstSolid(sample, touches, mid, m, hi, b, depth-1, budget, safeTime);
}
}

bool Ballpark::ConfigureFixedPortalPair(ID ship, const Vector3d& a, const Vector3d& b, double radius)
{
	fixed_portal::Pair pair{Coordinates(a), Coordinates(b), radius};
	if (inEvolve || !fixed_portal::IsValid(pair) || !mBalls[ship])
		return false;
	mFixedPortals = pair;
	mFixedPortalShip = ship;
	mFixedPortalEnabled = true;
	return true;
}

void Ballpark::ClearFixedPortalPair()
{
	mFixedPortalEnabled = false;
	// A completed step remains available for the client's interpolated samples.
}

bool Ballpark::IsPortalStep(const Ball* ball) const
{
	return mPortalStep.active && ball->mId == mPortalStep.ship;
}

void Ballpark::RetireFixedPortalStep()
{
	if (mPortalStep.active)
	{
		Ball* previous = mBalls[mPortalStep.ship];
		if (previous && previous->ClassType() == ClientBall::ClassType_())
			static_cast<ClientBall*>(previous)->RetireFixedPortalStep();
	}
	mPortalStep.active = false;
}

void Ballpark::PrepareFixedPortalStep()
{
	RetireFixedPortalStep();
	if (!mFixedPortalEnabled || mFreeBalls.size() != 1 || !(dt > 0))
		return;
	Ball* ball = mFreeBalls.begin()->second;
	if (ball->mId != mFixedPortalShip || ball->isMoribund || ball->mInDeadBubble ||
	    !ball->isMassive || ball->isCloaked || ball->mMiniBalls.GetSize() ||
	    ball->mMiniCapsules.GetSize() || ball->mMiniBoxes.GetSize() ||
	    (ball->mMode != DSTBALL_STOP && ball->mMode != DSTBALL_GOTO))
		return;

	const double mass = ball->mMass * ball->mAgility;
	if (!(mass > 0.0) || !(mFriction > 0.0))
		return;
	const auto advance = [&](Motion m, const Vector3d& accel, double seconds) {
		Vector3d displacement(0, 0, 0);
		Integrate(displacement, m.v, accel, mass, mFriction, ball->mTimeFactor, seconds);
		m.p += displacement;
		return m;
	};
	const Motion start{ball->mNewPos, ball->mNewVel};
	const auto source = [&](double t) { return advance(start, ball->mLastG, t); };
	fixed_portal::Hit hit{};
	if (!fixed_portal::FindCrossing(mFixedPortals, ball->mRadius, dt, [&](double t) {
		    const Motion m = source(t);
		    return fixed_portal::Sample{Coordinates(m.p), Coordinates(m.v)};
	    }, hit))
		return;

	// A one-ship sandbox can afford an all-static scan when a crossing is possible.
	// Using the ship's current partition would miss remote exit obstacles.
	VectorOfBalls spheres;
	BallIterator it(&mBalls);
	while (auto* other = it++)
		if (!other->isFree && !other->isMoribund && !other->isCloaked &&
		    !CollisionBallNeighborIgnore(ball, other))
			spheres.push_back(other);

	const auto touches = [&](const Vector3d& a, const Vector3d& b, double padding) {
		const double radius = ball->mRadius + padding;
		const Vector3d ab = b-a;
		const double length2 = ab.LengthSq();
		for (const auto* sphere : spheres)
		{
			const Vector3d ap = sphere->mNewPos-a;
			const double u = length2 > 0 ? std::clamp((ap*ab)/length2, 0.0, 1.0) : 0.0;
			const double r = radius+sphere->mRadius;
			if ((ap - ab*u).LengthSq() <= r*r)
				return true;
		}
		// Bound the entire chord for boxes and capsules, then subdivide in
		// time. A zero-length native overlap query also covers end caps,
		// edges and occupied exits without depending on a sweep normal.
		const Vector3d mid = a + ab*0.5;
		const float bound = std::nextafter(static_cast<float>(radius + 0.5*std::sqrt(length2)),
		                                   std::numeric_limits<float>::infinity());
		for (const auto& item : mStaticCollidables)
		{
			auto* shape = item.second;
			double u = 0;
			Vector3d normal;
			if (!shape->isMoribund && shape->CheckCollision(mid, mid, bound, normal, u))
				return true;
		}
		return false;
	};

	double solidTime = 0;
	unsigned sourceBudget = 1024, exitBudget = 1024;
	Motion entry = source(hit.seconds);
	entry.p = Vector(hit.point); // Root finder snaps Z to the exact portal plane.
	if (FirstSolid(source, touches, 0, start, hit.seconds, entry, 32, sourceBudget, solidTime))
		return; // Solid before or on entrance: leave the entire tick to the original solver.

	const Motion exit{Vector(fixed_portal::MapPoint(mFixedPortals, hit.entrance, hit.point)), Turn(entry.v)};
	if (touches(exit.p, exit.p, 0.0))
		return; // No room to place this ship. Stay on the source trajectory.
	const Vector3d destinationForce = Turn(ball->mLastG);
	const auto destination = [&](double t) { return advance(exit, destinationForce, t); };
	const double left = dt-hit.seconds;
	const Motion end = destination(left);
	if (!fixed_portal::IsFinite(Coordinates(end.p)) || !fixed_portal::IsFinite(Coordinates(end.v)))
		return;
	const bool stopped = FirstSolid(destination, touches, 0, exit, left, end, 32, exitBudget, solidTime);

	const auto& pair = mFixedPortals;
	const Vec3 entryCenter = hit.entrance == 0 ? pair.a : pair.b;
	const Vec3 exitCenter = hit.entrance == 0 ? pair.b : pair.a;
	const double exitTime = stopped ? solidTime : left;
	unsigned rimBudget = 512;
	if (!ClearsRim(source, entryCenter, pair.radius, ball->mRadius, 0, start, hit.seconds, entry, rimBudget)
	    || !ClearsRim(destination, exitCenter, pair.radius, ball->mRadius, 0, exit, exitTime, destination(exitTime), rimBudget))
		return;

	auto& step = mPortalStep;
	step.ship = ball->mId;
	step.pair = mFixedPortals;
	step.active = true;
	mLastReferenceTime = -1;
	step.duration = dt;
	step.crossing = hit.seconds;
	step.solid = stopped ? hit.seconds+solidTime : std::numeric_limits<double>::infinity();
	step.entrance = hit.entrance;
	step.start = start.p;
	step.velocity = start.v;
	step.acceleration = ball->mLastG;
	step.exit = exit.p;
	step.exitVelocity = exit.v;
	step.mass = mass;
	step.friction = mFriction;
	step.timeFactor = ball->mTimeFactor;
	step.rotation = ball->mNewRot;
	step.omega = ball->mNewAngVel;
	step.torque = ball->mTorque;
	step.roll = ball->mRoll;
	step.tau = static_cast<float>(mass * ball->mRotAgility / mFriction);
	mCollisionLocations.erase(ball->mId);
	// Legacy orientation also reads the last steering point while coasting in STOP.
	ball->mGoto = Vector(fixed_portal::MapPoint(step.pair, hit.entrance, Coordinates(ball->mGoto)));
}

void Ballpark::SampleFixedPortalMotion(double seconds, Vector3d& p, Vector3d& v)
{
	const auto& s = mPortalStep;
	const double t = std::clamp(seconds, 0.0, s.duration);
	const bool emerged = t >= s.crossing;
	p = emerged ? s.exit : s.start;
	v = emerged ? s.exitVelocity : s.velocity;
	Vector3d d(0, 0, 0);
	Integrate(d, v, emerged ? Turn(s.acceleration) : s.acceleration, s.mass, s.friction, s.timeFactor,
	          std::min(t, s.solid) - (emerged ? s.crossing : 0.0));
	p += d;
	if (t >= s.solid)
		v = Vector3d(0, 0, 0);
}

void Ballpark::SampleFixedPortalRotation(double fraction, Quaternion& q, Vector3& omega)
{
	const auto& s = mPortalStep;
	const double f = std::clamp(fraction, 0.0, 1.0);
	q = s.rotation;
	omega = s.omega;
	if (f > 0)
		ApplyTorque(q, omega, s.torque, s.roll, s.tau, static_cast<float>(f));
	if (f*s.duration >= s.crossing)
	{
		q *= Quaternion(0.f, 1.f, 0.f, 0.f);
		omega.x = -omega.x;
		omega.z = -omega.z;
	}
}
