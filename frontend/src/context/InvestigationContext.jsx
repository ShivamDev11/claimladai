import { createContext, useContext, useMemo, useState } from "react";

const InvestigationContext = createContext(null);

export function InvestigationProvider({ children }) {
  const [investigation, setInvestigation] = useState(null);
  const [appeal, setAppeal] = useState(null);

  const value = useMemo(
    () => ({ investigation, setInvestigation, appeal, setAppeal }),
    [investigation, appeal],
  );

  return (
    <InvestigationContext.Provider value={value}>
      {children}
    </InvestigationContext.Provider>
  );
}

export function useInvestigation() {
  const context = useContext(InvestigationContext);
  if (!context) {
    throw new Error("useInvestigation must be used within InvestigationProvider");
  }
  return context;
}
