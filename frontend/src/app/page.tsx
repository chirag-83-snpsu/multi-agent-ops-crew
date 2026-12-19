import { HeroSection } from "@/components/kinetic/HeroSection";
import { SkewedMarquee } from "@/components/kinetic/SkewedMarquee";
import { CrewDrawerList } from "@/components/kinetic/CrewDrawerList";
import { BrutalistOpsConsole } from "@/components/console/BrutalistOpsConsole";
import { KpiAndRunsSection } from "@/components/runs/KpiAndRunsSection";
import { GiantCtaFooter } from "@/components/kinetic/GiantCtaFooter";

export default function HomePage() {
  return (
    <main className="min-h-screen bg-[#FF4D00] text-black">
      <HeroSection />
      <SkewedMarquee />
      <CrewDrawerList />
      <BrutalistOpsConsole />
      <KpiAndRunsSection />
      <GiantCtaFooter />
    </main>
  );
}
