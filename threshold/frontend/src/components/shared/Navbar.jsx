import { useEffect, useState } from 'react';
import { Link, useLocation } from 'react-router-dom';
import { Menu, X } from 'lucide-react';
import { Activity, ShieldAlert, Target, Compass, Database, ScrollText, Satellite, Columns } from 'lucide-react';
import { Sprout } from 'lucide-react';
import { Vote } from 'lucide-react';
import { History } from 'lucide-react';
import { Newspaper } from 'lucide-react';
import { HeartHandshake } from 'lucide-react';
import { Building2 } from 'lucide-react';

export default function Navbar() {
  const loc = useLocation();
  const path = loc.pathname;
  // Small screens: the links fold into a menu (closed again on every route change).
  const [menuOpen, setMenuOpen] = useState(false);
  useEffect(() => setMenuOpen(false), [path]);

  const getLinkClass = (p) => 
    `flex items-center space-x-2 text-sm font-medium transition-colors ${
      path === p ? 'text-teal-light border-b-2 border-teal-light pb-1' : 'text-grey-mid hover:text-white'
    }`;

  return (
    <nav aria-label="Main" onKeyDown={(e) => { if (e.key === 'Escape') setMenuOpen(false); }} className="fixed top-0 left-0 right-0 z-50 bg-navy/80 backdrop-blur-md border-b border-grey-dark/50">
      <div className="max-w-7xl mx-auto px-6 h-16 flex items-center justify-between">
        
        {/* LOGO */}
        <div className="flex items-center space-x-3">
          <Activity className="h-6 w-6 text-teal-light" aria-hidden="true" />
          <Link to="/" className="text-xl font-bold tracking-widest bg-clip-text text-transparent bg-gradient-to-r from-teal-light to-white">
            THRESHOLD
          </Link>
        </div>

        {/* NAVIGATION LINKS */}
        <div id="main-nav-links" className={`${menuOpen ? 'flex' : 'hidden'} absolute left-0 right-0 top-16 flex-col items-start gap-4 border-b border-grey-dark/50 bg-navy/95 px-6 py-4 md:static md:flex md:flex-row md:items-center md:gap-0 md:space-x-8 md:border-0 md:bg-transparent md:p-0 md:pt-1`}>
          <Link to="/" className={getLinkClass('/')}>
            <Compass className="h-4 w-4"/> <span>War Room</span>
          </Link>
          <Link to="/triage" className={getLinkClass('/triage')}>
            <ShieldAlert className="h-4 w-4"/> <span>Triage</span>
          </Link>
          <Link to="/funding-gap" className={getLinkClass('/funding-gap')}>
            <Target className="h-4 w-4"/> <span>Funding Gap</span>
          </Link>
          <Link to="/counterfactual" className={getLinkClass('/counterfactual')}>
            <Database className="h-4 w-4"/> <span>Counterfactual</span>
          </Link>
          <Link to="/ledger" className={getLinkClass('/ledger')}>
            <ScrollText className="h-4 w-4"/> <span>Ledger</span>
          </Link>
          <Link to="/impact" className={path.startsWith('/impact') ? getLinkClass(path) : getLinkClass('/impact')}>
            <Sprout className="h-4 w-4"/> <span>Impact</span>
          </Link>
          <Link to="/sources" className={getLinkClass('/sources')}>
            <Satellite className="h-4 w-4"/> <span>Sources</span>
          </Link>
          <Link to="/compare" className={getLinkClass('/compare')}>
            <Columns className="h-4 w-4"/> <span>Compare</span>
          </Link>
          <Link to="/vote" className={getLinkClass('/vote')}>
            <Vote className="h-4 w-4"/> <span>Vote</span>
          </Link>
          <Link to="/backtest" className={getLinkClass('/backtest')}>
            <History className="h-4 w-4"/> <span>Backtest</span>
          </Link>
          <Link to="/brief" className={getLinkClass('/brief')}>
            <Newspaper className="h-4 w-4"/> <span>This week</span>
          </Link>
          <Link to="/matching" className={path.startsWith('/matching') ? getLinkClass(path) : getLinkClass('/matching')}>
            <HeartHandshake className="h-4 w-4"/> <span>Matching</span>
          </Link>
          <Link to="/ngos" className={path.startsWith('/ngo') ? getLinkClass(path) : getLinkClass('/ngos')}>
            <Building2 className="h-4 w-4"/> <span>NGOs</span>
          </Link>
          <Link to="/fund" className={getLinkClass('/fund')}>
            <span className="bg-teal/20 text-teal-light px-3 py-1 rounded-full text-xs font-bold uppercase tracking-wider">
              Threshold Fund
            </span>
          </Link>
        </div>

        {/* TOUR + TEAM BADGE */}
        <div className="flex items-center gap-3">
          <button
            type="button"
            onClick={() => setMenuOpen((open) => !open)}
            aria-expanded={menuOpen}
            aria-controls="main-nav-links"
            aria-label={menuOpen ? "Close menu" : "Open menu"}
            className="md:hidden rounded p-1.5 text-grey-mid hover:bg-white/10 hover:text-white"
          >
            {menuOpen ? <X className="h-5 w-5" aria-hidden="true" /> : <Menu className="h-5 w-5" aria-hidden="true" />}
          </button>
          <button
            type="button"
            aria-label="Start the guided tour"
            onClick={() => window.dispatchEvent(new CustomEvent("restart-tour"))}
            className="flex items-center gap-1.5 text-[11px] font-mono text-teal-light border border-teal-light/30 px-2.5 py-1 rounded hover:bg-teal-light/10 transition-colors"
          >
            <span aria-hidden="true">▶</span> Tour
          </button>
          <div className="text-[10px] font-mono text-grey-mid border border-grey-mid/30 px-2 py-1 rounded">
            CODE BLUE
          </div>
        </div>
      </div>
    </nav>
  );
}
