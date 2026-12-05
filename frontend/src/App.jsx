import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";
import { InvestigationProvider } from "./context/InvestigationContext.jsx";
import SiteLayout from "./components/SiteLayout.jsx";
import LandingPage from "./pages/LandingPage.jsx";
import NewInvestigationPage from "./pages/NewInvestigationPage.jsx";
import ResultsPage from "./pages/ResultsPage.jsx";
import AppealPage from "./pages/AppealPage.jsx";
import AboutPage from "./pages/AboutPage.jsx";

export default function App() {
  return (
    <BrowserRouter>
      <InvestigationProvider>
        <SiteLayout>
          <Routes>
            <Route path="/" element={<LandingPage />} />
            <Route path="/investigation/new" element={<NewInvestigationPage />} />
            <Route path="/investigation/results" element={<ResultsPage />} />
            <Route path="/investigation/appeal" element={<AppealPage />} />
            <Route path="/about" element={<AboutPage />} />
            <Route path="*" element={<Navigate to="/" replace />} />
          </Routes>
        </SiteLayout>
      </InvestigationProvider>
    </BrowserRouter>
  );
}
