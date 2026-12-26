import React from "react";

// Vite serves public/ at the site root: /branding/..., not /public/branding/...
export const KODRA_LOGO_ICON = "/branding/kodra_logo_icon.svg";
export const KODRA_LOGO = "/branding/kodra_logo.svg";

export const KodraLogo: React.FC<{ className?: string }> = ({ className = "h-7 w-7" }) => (
  <img src={KODRA_LOGO_ICON} alt="Kodra" className={`${className} shrink-0 object-contain`} />
);
