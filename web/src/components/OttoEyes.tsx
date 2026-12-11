import { memo, useRef } from "react";
import { OttoIcon } from "@/components/icons/OttoIcon";
import { type EyeGeometry, useEyeTracking } from "@/components/useEyeTracking";

// Eye geometry in OttoIcon's viewBox (0 0 1024 1024); radii measured off its
// main-eye paths.
const WHITE_RADIUS = 71.3;
const PUPIL_RADIUS = 55.9;
const OTTO_EYES: EyeGeometry = {
  viewBox: { width: 1024, height: 1024 },
  // Right eye first, then left, matching the `g.otto-pupil` order in OttoIcon.
  // The buddy starfish has no pupil groups, so its eyes stay still.
  eyeCenters: [
    { cx: 619.1, cy: 520.6 },
    { cx: 413.8, cy: 520.6 },
  ],
  // Capped below the geometric max (~15.4) to keep the travel-to-eye-size
  // ratio (~13% of the white radius) of the previous mascots.
  maxOffset: Math.min(9.3, WHITE_RADIUS - PUPIL_RADIUS),
  pupilSelector: "g.otto-pupil",
};

/**
 * The Omnigent starfish mascot (Otto) with eyes that follow the pointer and the
 * text caret; the tracking itself lives in useEyeTracking.
 */
export const OttoEyes = memo(function OttoEyes({ className }: { className?: string }) {
  const svgRef = useRef<SVGSVGElement>(null);
  useEyeTracking(svgRef, OTTO_EYES);
  return (
    <OttoIcon
      ref={svgRef}
      className={className}
      // The hero mascot is meaningful (not decorative), so OttoIcon's
      // decorative aria-hidden default is overridden with image semantics.
      role="img"
      aria-label="Omnigent"
      aria-hidden={false}
    />
  );
});
