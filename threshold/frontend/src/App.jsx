import { Suspense, lazy } from "react";
import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";

import DemoBanner from "./components/shared/DemoBanner";
import Navbar from "./components/shared/Navbar";
import { MAIN_CONTENT_ID, OfflineBanner, SkipLink } from "./components/Pwa";

// Route-level code splitting: globe.gl/three.js only load with the Home page.
const Home = lazy(() => import("./pages/Home"));
const TriagePage = lazy(() => import("./pages/TriagePage"));
const RegionPage = lazy(() => import("./pages/RegionPage"));
const CounterfactualPage = lazy(() => import("./pages/CounterfactualPage"));
const FundingGapPage = lazy(() => import("./pages/FundingGapPage"));
const FundPage = lazy(() => import("./pages/FundPage"));
const LedgerPage = lazy(() => import("./pages/LedgerPage"));
const DataSourcesPage = lazy(() => import("./pages/DataSourcesPage"));
const ImpactPage = lazy(() => import("./pages/ImpactPage"));
const ImpactRoundPage = lazy(() => import("./pages/ImpactRoundPage"));

const ComparePage = lazy(() => import("./pages/ComparePage"));
const VotePage = lazy(() => import("./pages/VotePage"));
const BacktestPage = lazy(() => import("./pages/BacktestPage"));
// Sponsor matching pools: list and one pool with its matches.
const MatchingPage = lazy(() => import("./pages/MatchingPage"));
const MatchingPoolPage = lazy(() => import("./pages/MatchingPoolPage"));
// Off the entry chunk: the tour widget (17 kB of source) and the service worker update toast.
const TourNarrator = lazy(() => import("./components/Tour/TourNarrator"));
const UpdateToast = lazy(() => import("./components/Pwa/UpdateToast"));
// Embeddable NGO widget: its own small chunk, rendered without the app chrome.
const EmbedPage = lazy(() => import("./pages/EmbedPage"));
// Shareable donation receipt (no nav link; reached from the donate modal or a shared URL).
const ReceiptPage = lazy(() => import("./pages/ReceiptPage"));
// Operator dashboard: reachable by URL only (not in the navbar), own chunk.
const AdminPage = lazy(() => import("./pages/AdminPage"));
// Weekly region briefs, all regions on one page.
const BriefPage = lazy(() => import("./pages/BriefPage"));
// NGO portal: public directory and profiles, sign-up, and the wallet-signed NGO dashboard.
const NgoDirectoryPage = lazy(() => import("./pages/NgoDirectoryPage"));
const NgoProfilePage = lazy(() => import("./pages/NgoProfilePage"));
const NgoRegisterPage = lazy(() => import("./pages/NgoRegisterPage"));
const NgoDashboardPage = lazy(() => import("./pages/NgoDashboardPage"));

function PageFallback() {
  return (
    <div className="flex min-h-[60vh] items-center justify-center" role="status">
      <div className="h-10 w-10 animate-spin rounded-full border-4 border-teal/30 border-t-teal-light" />
      <span className="sr-only">Loading…</span>
    </div>
  );
}

export function AppRoutes() {
  return (
    <div className="flex min-h-screen flex-col bg-navy text-white">
      <SkipLink />
      <Navbar />
      <main id={MAIN_CONTENT_ID} tabIndex={-1} className="flex flex-1 flex-col pt-16">
        <DemoBanner />
        <OfflineBanner />
        <Suspense fallback={<PageFallback />}>
          <Routes>
            <Route path="/" element={<Home />} />
            <Route path="/triage" element={<TriagePage />} />
            <Route path="/region/:regionId" element={<RegionPage />} />
            <Route path="/counterfactual" element={<CounterfactualPage />} />
            <Route path="/funding-gap" element={<FundingGapPage />} />
            <Route path="/fund" element={<FundPage />} />
            <Route path="/ledger" element={<LedgerPage />} />
            <Route path="/sources" element={<DataSourcesPage />} />
            <Route path="/impact" element={<ImpactPage />} />
            <Route path="/impact/:roundId" element={<ImpactRoundPage />} />

            <Route path="/compare" element={<ComparePage />} />
            <Route path="/receipt/:receiptId" element={<ReceiptPage />} />
            <Route path="/vote" element={<VotePage />} />
            <Route path="/backtest" element={<BacktestPage />} />
            <Route path="/admin" element={<AdminPage />} />
            <Route path="/brief" element={<BriefPage />} />
            <Route path="/matching" element={<MatchingPage />} />
            <Route path="/matching/:poolId" element={<MatchingPoolPage />} />
            <Route path="/ngos" element={<NgoDirectoryPage />} />
            <Route path="/ngos/:ngoId" element={<NgoProfilePage />} />
            <Route path="/ngo" element={<NgoDashboardPage />} />
            <Route path="/ngo/register" element={<NgoRegisterPage />} />
            <Route path="*" element={<Navigate to="/" replace />} />
          </Routes>
        </Suspense>
      </main>
      <Suspense fallback={null}>
        <TourNarrator />
        <UpdateToast />
      </Suspense>
    </div>
  );
}

/** /embed/* renders bare (no navbar, banner or tour) so it can sit in an NGO's iframe. */
export function TopLevelRoutes() {
  return (
    <Routes>
      <Route
        path="/embed/:regionId"
        element={
          <Suspense fallback={null}>
            <EmbedPage />
          </Suspense>
        }
      />
      <Route path="*" element={<AppRoutes />} />
    </Routes>
  );
}

function App() {
  return (
    <BrowserRouter future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
      <TopLevelRoutes />
    </BrowserRouter>
  );
}

export default App;
