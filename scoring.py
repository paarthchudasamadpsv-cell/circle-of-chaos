"""Deterministic computer-vision Circle Accuracy Score (CAS)."""
from dataclasses import dataclass
import cv2
import numpy as np

@dataclass
class Analysis:
    score: float
    radial_accuracy: float
    smoothness: float
    roundness: float
    preview: np.ndarray

class ImageAnalysisError(ValueError):
    pass

def cas_score(s1,s2,s3,weights=None):
    """CAS from radial, smoothness, and roundness metrics normalized to 100."""
    vals=np.asarray([s1,s2,s3],dtype=float)
    if not np.all(np.isfinite(vals)) or np.any(vals<0) or np.any(vals>100):
        raise ValueError("All CAS metrics must be between 0 and 100")
    weights=weights or {"radial":41.2,"smoothness":29.4,"roundness":29.4}
    vals_w=np.asarray([weights[k] for k in ("radial","smoothness","roundness")],dtype=float)
    if not np.all(np.isfinite(vals_w)) or np.any(vals_w<0) or vals_w.sum()<=0:
        raise ValueError("CAS weights must be nonnegative and have a positive total")
    return float(np.clip(np.dot(vals,vals_w)/vals_w.sum(),0,100))

def _radial_profile(points, center, bins=360):
    dx=points[:,0]-center[0]; dy=points[:,1]-center[1]
    radii=np.hypot(dx,dy); angles=np.mod(np.arctan2(dy,dx),2*np.pi)
    idx=np.floor(angles*bins/(2*np.pi)).astype(int)%bins
    profile=np.full(bins,np.nan,dtype=float)
    for i in range(bins):
        vals=radii[idx==i]
        if len(vals): profile[i]=np.median(vals)
    present=np.isfinite(profile)
    if present.sum()<3: raise ImageAnalysisError("The outline is too incomplete to measure reliably. Draw more of the circle and try again.")
    # Interpolate missing angles so the radial smoothness profile stays finite.
    profile=np.interp(np.arange(bins),np.flatnonzero(present),profile[present],period=bins)
    return profile

def analyse_image(image,settings=None):
    """Analyze a centered drawing and return its three CAS component metrics."""
    if image is None or not isinstance(image,np.ndarray) or image.size==0:
        raise ImageAnalysisError("No image was received. Take a photo or choose an image file.")
    if image.ndim==2: gray=image
    elif image.ndim==3 and image.shape[2]>=3: gray=cv2.cvtColor(image[:,:,:3],cv2.COLOR_RGB2GRAY)
    else: raise ImageAnalysisError("This image format isn't supported. Use a JPEG or PNG photo.")
    h,w=gray.shape
    if min(h,w)<250: raise ImageAnalysisError("The image is too small to score. Use a sharper drawing or photo at least 250 pixels wide.")
    if float(gray.std())<12: raise ImageAnalysisError("The image appears blank. Draw a circle or retake the photo, then try again.")
    side=min(h,w); top=(h-side)//2; left=(w-side)//2
    crop=gray[top:top+side,left:left+side]
    size=700
    rect=cv2.resize(crop,(size,size),interpolation=cv2.INTER_AREA if side>size else cv2.INTER_CUBIC)
    margin=35; roi=rect[margin:size-margin,margin:size-margin]
    bw=cv2.adaptiveThreshold(roi,255,cv2.ADAPTIVE_THRESH_GAUSSIAN_C,cv2.THRESH_BINARY_INV,41,13)
    bw=cv2.morphologyEx(bw,cv2.MORPH_CLOSE,cv2.getStructuringElement(cv2.MORPH_ELLIPSE,(7,7)))
    n,labels,stats,_=cv2.connectedComponentsWithStats(bw,8)
    areas=stats[1:,cv2.CC_STAT_AREA]
    largest=int(areas.max()) if len(areas) else 0
    min_area=max(24,bw.size*.00006)
    kept=[i for i in range(1,n) if stats[i,cv2.CC_STAT_AREA]>=max(min_area,largest*.015)]
    clean=np.zeros_like(bw)
    if kept:
        main=max(kept,key=lambda i:stats[i,cv2.CC_STAT_AREA])
        mx=stats[main,cv2.CC_STAT_LEFT]+stats[main,cv2.CC_STAT_WIDTH]/2
        my=stats[main,cv2.CC_STAT_TOP]+stats[main,cv2.CC_STAT_HEIGHT]/2
        scale=float(np.hypot(stats[main,cv2.CC_STAT_WIDTH],stats[main,cv2.CC_STAT_HEIGHT]))
        for i in kept:
            if i!=main:
                area=stats[i,cv2.CC_STAT_AREA]
                x=stats[i,cv2.CC_STAT_LEFT]+stats[i,cv2.CC_STAT_WIDTH]/2
                y=stats[i,cv2.CC_STAT_TOP]+stats[i,cv2.CC_STAT_HEIGHT]/2
                component=np.uint8(labels==i)*255
                contours_i,_=cv2.findContours(component,cv2.RETR_EXTERNAL,cv2.CHAIN_APPROX_SIMPLE)
                pts_i=np.vstack(contours_i) if contours_i else np.empty((0,1,2),np.int32)
                hull_area=cv2.contourArea(cv2.convexHull(pts_i)) if len(pts_i)>=3 else 0
                solidity=area/(hull_area+1e-9)
                if area>=largest*.20 and solidity<.45 and np.hypot(x-mx,y-my)>max(55,scale*.14):
                    raise ImageAnalysisError("I found more than one substantial drawing. Please leave one circle on the paper and try again.")
            clean[labels==i]=255
    if cv2.countNonZero(clean)<60:
        raise ImageAnalysisError("No clear drawing was found. Draw larger with a dark pen on plain white paper and retake the photo.")
    contours,_=cv2.findContours(clean,cv2.RETR_EXTERNAL,cv2.CHAIN_APPROX_NONE)
    c=max(contours,key=cv2.contourArea)
    if len(c)<20 or cv2.arcLength(c,False)<45:
        raise ImageAnalysisError("The drawing is too short or faint to score. Please draw a larger, darker shape.")
    pts=c[:,0,:].astype(np.float32)
    ellipse=cv2.fitEllipse(c) if len(c)>=5 else None
    if ellipse is None: raise ImageAnalysisError("I couldn't estimate the circle shape reliably. Retake the photo with the drawing centered.")
    (cx,cy),(axis_a,axis_b),_=ellipse
    major=max(axis_a,axis_b); minor=min(axis_a,axis_b)
    if major<20: raise ImageAnalysisError("The drawing is too small to measure. Please draw a larger circle.")
    profile=_radial_profile(pts,(cx,cy))
    mean_r=float(profile.mean())
    if mean_r<=1: raise ImageAnalysisError("I couldn't estimate the circle radius. Retake the photo with the drawing centered.")
    cv_r=float(profile.std()/mean_r)
    # Event tolerance settings: allow ordinary hand variation without making the
    # stronger geometric metrics insensitive to visibly irregular outlines.
    tol=(settings or {}).get("tolerances",{})
    s1=float(np.clip(100*(1-cv_r/float(tol.get("radial_cv",.09))),0,100))
    # Suppress pixel-scale threshold jitter before measuring local shape changes.
    # The 5-degree circular median retains broad dents/bumps while avoiding a
    # penalty for one-pixel contour stair-steps at 1-degree sampling.
    smooth_profile=np.median(np.stack([np.roll(profile,k) for k in range(-2,3)]),axis=0)
    second=np.roll(smooth_profile,-1)-2*smooth_profile+np.roll(smooth_profile,1)
    e_s=float(np.sqrt(np.mean(second**2))/mean_r)
    s2=float(np.clip(100*(1-e_s/float(tol.get("smoothness_error",.015))),0,100))
    e_r=float(1-minor/(major+1e-9))
    s3=float(np.clip(100*(1-e_r/float(tol.get("ellipticity_error",.10))),0,100))
    total=cas_score(s1,s2,s3,(settings or {}).get("cas_weights"))
    vis=cv2.cvtColor(rect,cv2.COLOR_GRAY2RGB)
    cv2.drawContours(vis,[c+np.array([[[margin,margin]]])],-1,(20,130,255),2)
    return Analysis(round(total,1),round(s1,1),round(s2,1),round(s3,1),vis)

def refund_for_score(score,tiers=None):
    """Single authoritative refund schedule; return integer rupees."""
    s=float(score)
    if not 0<=s<=100: raise ValueError("Score must be between 0 and 100")
    tiers=tiers or [{"min_score":0,"refund":0},{"min_score":50,"refund":6},{"min_score":60,"refund":9},{"min_score":70,"refund":12},{"min_score":80,"refund":18},{"min_score":90,"refund":30}]
    eligible=[tier for tier in tiers if s>=int(tier["min_score"])]
    return int(max(eligible,key=lambda tier:int(tier["min_score"]))["refund"])

def chocolate_for_score(score,threshold=90):
    """Return whether the 90+ reward includes a chocolate."""
    s=float(score)
    if not 0<=s<=100: raise ValueError("Score must be between 0 and 100")
    return s>=int(threshold)
