import { LandingPage } from "@/components/pages/LandingPage";

export const metadata = {
  title: "Orbit — One workspace that keeps everything in motion",
  description:
    "Orbit connects dashboards, projects, and reports across every device in one continuous workspace. Start free.",
  openGraph: {
    title: "Orbit — One workspace that keeps everything in motion",
    description:
      "Dashboards, projects, and reports, beautifully connected across every device.",
  },
};

export default function Index() {
  return <LandingPage />;
}
