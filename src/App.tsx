import { lazy, Suspense, useCallback, useState } from 'react';
import {
  Activity,
  Calculator,
  CalendarDays,
  FileSpreadsheet,
  Landmark,
  LayoutDashboard,
  Menu,
  Server,
  SlidersHorizontal,
  X,
} from 'lucide-react';
import type { NavPage } from './pages/DashboardPage';

const AnalyticsPage = lazy(() => import('./pages/AnalyticsPage').then((m) => ({ default: m.AnalyticsPage })));
const BatchPricingPage = lazy(() => import('./pages/BatchPricingPage').then((m) => ({ default: m.BatchPricingPage })));
const BondsPage = lazy(() => import('./pages/BondsPage').then((m) => ({ default: m.BondsPage })));
const DashboardPage = lazy(() => import('./pages/DashboardPage').then((m) => ({ default: m.DashboardPage })));
const ElasticityPage = lazy(() => import('./pages/ElasticityPage').then((m) => ({ default: m.ElasticityPage })));
const MarketDataPage = lazy(() => import('./pages/MarketDataPage').then((m) => ({ default: m.MarketDataPage })));
const MonitoringPage = lazy(() => import('./pages/MonitoringPage').then((m) => ({ default: m.MonitoringPage })));
const PricingCalculatorPage = lazy(() =>
  import('./pages/PricingCalculatorPage').then((m) => ({ default: m.PricingCalculatorPage })),
);

interface NavItem {
  id: NavPage;
  label: string;
  description: string;
  icon: typeof LayoutDashboard;
}

const NAV_ITEMS: NavItem[] = [
  {
    id: 'dashboard',
    label: 'Dashboard',
    description: 'Portfolio metrics, yield curves, sensitivity, and recent valuation activity',
    icon: LayoutDashboard,
  },
  {
    id: 'bonds',
    label: 'Bond Management',
    description: 'Register fixed-income instruments, filter registry, and inspect cash-flow schedules',
    icon: Landmark,
  },
  {
    id: 'market-data',
    label: 'Market Data',
    description: 'Create and review holiday calendars and zero-coupon curve snapshots stored by the API',
    icon: CalendarDays,
  },
  {
    id: 'calculator',
    label: 'Pricing Calculator',
    description: 'Deterministic clean price, dirty price, accrued interest, and discounted cash flows',
    icon: Calculator,
  },
  {
    id: 'analytics',
    label: 'Analytics',
    description: 'Yield to maturity solver, Macaulay & modified duration, convexity, and rate sensitivity',
    icon: Activity,
  },
  {
    id: 'batch',
    label: 'Batch Pricing',
    description: 'CSV upload, per-record validation, fault-isolated batch valuation, and CSV export',
    icon: FileSpreadsheet,
  },
  {
    id: 'elasticity',
    label: 'Demand Elasticity',
    description: 'Configurable simulated price-demand scenarios separated from bond valuation',
    icon: SlidersHorizontal,
  },
  {
    id: 'monitoring',
    label: 'System Monitoring',
    description: 'Live API health, calculation volume, latency distribution, and error diagnostics',
    icon: Server,
  },
];

export default function App() {
  const [activePage, setActivePage] = useState<NavPage>('dashboard');
  const [selectedBondId, setSelectedBondId] = useState<string | undefined>(undefined);
  const [mobileNavOpen, setMobileNavOpen] = useState<boolean>(false);

  const handleNavigate = useCallback((page: NavPage, bondId?: string) => {
    if (bondId !== undefined) {
      setSelectedBondId(bondId);
    }
    setActivePage(page);
    setMobileNavOpen(false);
  }, []);

  const currentNav = NAV_ITEMS.find((item) => item.id === activePage) ?? NAV_ITEMS[0];

  const primaryHeaderCta = (() => {
    if (activePage === 'dashboard') {
      return { label: 'Price a Bond', target: 'calculator' as NavPage };
    }
    if (activePage === 'calculator') {
      return { label: 'Open Analytics', target: 'analytics' as NavPage };
    }
    if (activePage === 'analytics') {
      return { label: 'Batch Pricing', target: 'batch' as NavPage };
    }
    if (activePage === 'monitoring') {
      return { label: 'Pricing Calculator', target: 'calculator' as NavPage };
    }
    return { label: 'Bond Registry', target: 'bonds' as NavPage };
  })();

  const renderSidebarContent = () => (
    <div className="flex h-full flex-col bg-[#0c1322] border-r border-slate-800/90">
      {/* Wordmark */}
      <div className="flex h-14 items-center justify-between border-b border-slate-800/90 px-5">
        <button
          type="button"
          onClick={() => handleNavigate('dashboard')}
          className="text-left text-base font-semibold tracking-tight text-slate-100 hover:text-white"
        >
          BondForge
        </button>
        <button
          type="button"
          onClick={() => setMobileNavOpen(false)}
          className="rounded p-1 text-slate-400 hover:bg-slate-800 hover:text-slate-100 lg:hidden"
          aria-label="Close navigation"
        >
          <X className="h-4 w-4" />
        </button>
      </div>

      {/* Navigation */}
      <nav className="flex-1 space-y-1 px-3 py-4" aria-label="Primary navigation">
        {NAV_ITEMS.map((item) => {
          const Icon = item.icon;
          const isActive = item.id === activePage;
          return (
            <button
              key={item.id}
              type="button"
              onClick={() => handleNavigate(item.id)}
              aria-current={isActive ? 'page' : undefined}
              className={`flex w-full items-center gap-3 rounded-md px-3 py-2 text-sm font-medium transition-colors whitespace-nowrap ${
                isActive
                  ? 'bg-blue-600/15 text-blue-400 ring-1 ring-inset ring-blue-500/30'
                  : 'text-slate-400 hover:bg-slate-800/60 hover:text-slate-100'
              }`}
            >
              <Icon className="h-4 w-4 shrink-0" />
              <span className="truncate">{item.label}</span>
            </button>
          );
        })}
      </nav>

      {/* Footer Metadata */}
      <div className="border-t border-slate-800/90 px-5 py-3.5 text-[11px] text-slate-500">
        <p className="font-mono">REST API /api/v1</p>
      </div>
    </div>
  );

  return (
    <div className="flex min-h-screen bg-[#090e1a] text-slate-100">
      {/* Desktop Sidebar */}
      <aside className="hidden w-60 shrink-0 lg:block sticky top-0 h-screen">
        {renderSidebarContent()}
      </aside>

      {/* Mobile Drawer */}
      {mobileNavOpen && (
        <div className="fixed inset-0 z-50 flex lg:hidden">
          <div
            className="fixed inset-0 bg-slate-950/75"
            onClick={() => setMobileNavOpen(false)}
            aria-hidden="true"
          />
          <aside className="relative z-10 w-64 max-w-[80vw] h-full">
            {renderSidebarContent()}
          </aside>
        </div>
      )}

      {/* Main Content Area */}
      <div className="flex min-w-0 flex-1 flex-col">
        {/* Top Bar */}
        <header className="sticky top-0 z-20 flex h-14 items-center justify-between gap-4 border-b border-slate-800/90 bg-[#090e1a]/95 px-4 sm:px-6 backdrop-blur-sm">
          <div className="flex items-center gap-3 min-w-0">
            <button
              type="button"
              onClick={() => setMobileNavOpen(true)}
              className="rounded-md border border-slate-800 p-1.5 text-slate-300 hover:bg-slate-800 lg:hidden"
              aria-label="Open navigation"
            >
              <Menu className="h-4 w-4" />
            </button>
            <div className="flex items-center gap-2 text-sm min-w-0">
              <span className="hidden sm:inline text-slate-500">BondForge</span>
              <span className="hidden sm:inline text-slate-700">/</span>
              <h1 className="font-semibold text-slate-100 truncate">{currentNav.label}</h1>
            </div>
          </div>

          <button
            type="button"
            onClick={() => handleNavigate(primaryHeaderCta.target)}
            className="inline-flex items-center justify-center rounded-md bg-blue-600 px-3.5 py-1.5 text-xs font-medium text-white transition-colors hover:bg-blue-500 whitespace-nowrap shrink-0"
          >
            {primaryHeaderCta.label}
          </button>
        </header>

        {/* Page Container */}
        <main className="mx-auto w-full max-w-[1440px] flex-1 px-4 py-6 sm:px-6">
          <div className="mb-6">
            <p className="text-xs text-slate-400">{currentNav.description}</p>
          </div>

          <Suspense
            fallback={<div className="rounded-md border border-slate-800 bg-slate-900/40 px-4 py-8 text-center text-sm text-slate-400">Loading...</div>}
          >
            {activePage === 'dashboard' && <DashboardPage onNavigate={handleNavigate} />}
            {activePage === 'bonds' && <BondsPage onNavigate={handleNavigate} />}
            {activePage === 'market-data' && <MarketDataPage />}
            {activePage === 'calculator' && (
              <PricingCalculatorPage initialBondId={selectedBondId} onNavigate={handleNavigate} />
            )}
            {activePage === 'analytics' && (
              <AnalyticsPage initialBondId={selectedBondId} onNavigate={handleNavigate} />
            )}
            {activePage === 'batch' && <BatchPricingPage />}
            {activePage === 'elasticity' && <ElasticityPage />}
            {activePage === 'monitoring' && <MonitoringPage />}
          </Suspense>
        </main>
      </div>
    </div>
  );
}
