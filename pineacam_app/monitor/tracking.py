"""Anonymous, short-lived pose association for the fixed 640×640 crib view.

No face embeddings, image storage, predicted joints, or cross-session identity.
The operator should frame the crib with the intended subject alone first.
"""
import math
from dataclasses import dataclass


def midpoint(a, b):
    return ((a[0]+b[0])/2, (a[1]+b[1])/2)


@dataclass
class Torso:
    points: list
    center: tuple
    width: float
    hips: tuple | None
    length: float | None

    @classmethod
    def parse(cls, points):
        try:
            if len(points) != 34:
                return None
            xy = []
            for i in range(0, 34, 2):
                x, y = points[i:i+2]
                xy.extend((x, y) if 0 <= x < 640 and 0 <= y < 640 else (-1, -1))
        except (ValueError, TypeError, OverflowError):
            return None
        if min(xy[10:14]) < 0:
            return None
        left, right = xy[10:12], xy[12:14]
        width = math.dist(left, right)
        if width <= 35:
            return None
        center = midpoint(left, right)
        hips = midpoint(xy[22:24], xy[24:26]) if min(xy[22:26]) >= 0 else None
        length = math.dist(hips, center) if hips else None
        return cls(xy, center, width, hips, length)

    def in_box(self, box):
        x,y = self.center
        return box[0] <= x <= box[2] and box[1] <= y <= box[3]

    def distance(self, other, crowded):
        # Length stays steadier than shoulder span during a turn.
        scale = max(self.width, min(self.width*2.8, self.length or 0))
        shift = math.dist(self.center, other.center)/scale
        size = abs(math.log(other.width/self.width))
        if shift > (.53 if crowded else .78) or size > (1.05 if not crowded else .65):
            return math.inf
        shape = .16
        if self.hips and other.hips:
            hip_shift = math.dist(self.hips, other.hips)/scale
            length_change = abs(math.log(max(1,other.length)/max(1,self.length)))
            if hip_shift > .83 or length_change > .6:
                return math.inf
            shape = .42*hip_shift + .5*length_change
        elif crowded and (size > .26 or shift > .24):
            return math.inf
        return shift + .42*size + shape


class Subject:
    """Use current detections only. Ties, large jumps and stale tracks abstain."""
    def __init__(self):
        self.ref = None
        self.anchor = None
        self.time = self.crowded = self.last_seen = -math.inf
        self.mode = 'waiting'
        self.pending = None
        self.since = None
        self.generation = 0

    def update(self, t, detections, box):
        if t <= self.time:
            self.__init__()
        if t-self.time > .45:
            self.pending = None
        self.time = t
        crowded = len(detections) > 1
        if crowded:
            self.crowded = t
        valid = [torso for row in detections if (torso := Torso.parse(row))]
        candidates = [torso for torso in valid if torso.in_box(box)]
        if self.anchor:
            # Reject abrupt scale changes even with a single remaining box.
            # Shoulder foreshortening alone during a roll is allowed.
            anchor = self.anchor
            plausible=[c for c in candidates if c.width<=anchor.width*1.85 and
                       not (c.length and anchor.length and
                            not .58<c.length/anchor.length<1.7)]
            if candidates and not plausible:
                self.mode='changed'
                self.pending=None
                return []
            candidates=plausible
        if t-self.last_seen > 1.6:
            self.ref = None
        if not candidates:
            self.pending = None
            self.mode = 'outside' if valid else 'unclear' if detections else 'empty'
            return []
        selected = None
        if self.ref:
            ranked = sorted(((self.ref.distance(o,crowded),o) for o in candidates),key=lambda p:p[0])
            score, best = ranked[0]
            if score <= (.72 if crowded else 1.1) and (len(ranked)==1 or ranked[1][0]-score>.24):
                selected = best
            else:
                self.mode = 'ambiguous' if crowded else 'changed'
                return []
        else:
            if crowded or t-self.crowded < 1.5:
                self.pending = None
                self.mode = 'ambiguous'
                return []
            selected = candidates[0]
            # Parallel edges (e.g. crib rails) can produce two confident shoulders
            # without a person. Require supporting landmarks at acquisition only.
            pts=selected.points
            supporting=[j for j in range(17) if j not in (5,6) and pts[j*2]>=0]
            if len(supporting)<2 or not any(j in (0,1,2,11,12) for j in supporting):
                self.pending=None
                self.mode='unclear'
                return []
            if self.generation or math.isfinite(self.crowded):
                if not self.pending or self.pending.distance(selected,False) > .6:
                    self.since = t
                self.pending = selected
                if t-self.since < 1.0:
                    self.mode = 'acquiring'
                    return []
            self.generation += 1
            if self.anchor is None:
                self.anchor=selected
        self.mode = 'retained' if crowded else 'single'
        self.ref, self.last_seen, self.pending = selected, t, None
        return selected.points



def pose_640(points, width, height):
    """Restore COCO joint pairs from a stretched inference frame to the camera view."""
    if len(points) != 34:
        return []
    result = []
    for x, y in zip(points[::2], points[1::2]):
        if 0 <= x < width and 0 <= y < height:
            result.extend((int(x * 640 / width), int(y * 640 / height)))
        else:
            result.extend((-1, -1))
    return result
