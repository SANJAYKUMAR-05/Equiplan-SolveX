import type { Metadata } from "next";
import "./globals.css";
import "../legacy/style.css";
import "./theme-overrides.css";
export const metadata: Metadata = {title:"EquiPlan | SolveX", description:"Student availability and equitable event planning for Maatram HackForge 2026–27"};
export default function RootLayout({children}:{children:React.ReactNode}) {
 return <html lang="en"><body>{children}</body></html>;
}
