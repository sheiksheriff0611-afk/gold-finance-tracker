import React, { useState } from 'react';
import { MapPin, Navigation, AlertCircle, CheckCircle2, Loader2, X } from 'lucide-react';
import { AuthProvider, useAuth } from './context/AuthContext';
import Login from './pages/Login';
import Sidebar from './components/Sidebar';
import Navbar from './components/Navbar';
import Dashboard from './pages/Dashboard';
import LiveTracking from './pages/LiveTracking';
import CustomerVisits from './pages/CustomerVisits';
import GoldCollection from './pages/GoldCollection';
import CashCollection from './pages/CashCollection';
import Approvals from './pages/Approvals';
import Employees from './pages/Employees';
import Targets from './pages/Targets';
import Reports from './pages/Reports';
import Profile from './pages/Profile';

const MainLayout = () => {
  const {
    user,
    loading,
    isSalesExecutive,
    locationPromptOpen,
    setLocationPromptOpen,
    dismissLocationPrompt,
    gpsPermissionState,
    sharingLocation,
    locationSharingError,
    requestAndShareLocation,
    stopLocationSharing,
  } = useAuth();
  const [currentTab, setCurrentTab] = useState('dashboard');
  const [mobileOpen, setMobileOpen] = useState(false);

  if (loading) {
    return (
      <div className="min-h-screen bg-[#070c18] flex items-center justify-center">
        <div className="flex flex-col items-center gap-3">
          <div className="w-10 h-10 border-2 border-red-500 border-t-transparent rounded-full animate-spin" />
          <p className="text-xs text-red-400 font-semibold tracking-wider uppercase">Loading Karur Gold Finance Portal...</p>
        </div>
      </div>
    );
  }

  if (!user) {
    return <Login />;
  }

  const renderContent = () => {
    switch (currentTab) {
      case 'dashboard':
        return <Dashboard setCurrentTab={setCurrentTab} />;
      case 'tracking':
        return <LiveTracking />;
      case 'visits':
        return <CustomerVisits />;
      case 'gold':
        return <GoldCollection />;
      case 'cash':
        return <CashCollection />;
      case 'approvals':
        return <Approvals />;
      case 'employees':
        return <Employees />;
      case 'targets':
        return <Targets />;
      case 'reports':
        return <Reports />;
      case 'profile':
        return <Profile />;
      default:
        return <Dashboard setCurrentTab={setCurrentTab} />;
    }
  };

  return (
    <div className="min-h-screen bg-[#070c18] text-slate-100 flex">
      {/* Sidebar Navigation */}
      <Sidebar
        currentTab={currentTab}
        setCurrentTab={setCurrentTab}
        mobileOpen={mobileOpen}
        setMobileOpen={setMobileOpen}
      />

      {/* Main Content Area */}
      <div className="flex-1 flex flex-col lg:pl-64 min-w-0">
        <Navbar
          currentTab={currentTab}
          setCurrentTab={setCurrentTab}
          setMobileOpen={setMobileOpen}
        />

        <main className="flex-1 p-4 sm:p-6 lg:p-8 max-w-7xl w-full mx-auto space-y-4">
          {/* Persistent Sales Executive Location Sharing Banner */}
          {isSalesExecutive && (!user?.gps_enabled || gpsPermissionState === 'DENIED') && (
            <div className="p-3.5 rounded-xl bg-amber-950/70 border border-amber-500/50 flex flex-col sm:flex-row sm:items-center justify-between gap-3 text-xs text-amber-100 shadow-lg">
              <div className="flex items-start gap-2.5">
                <MapPin className="w-4 h-4 text-amber-400 shrink-0 mt-0.5" />
                <div>
                  <p className="font-bold text-amber-200">
                    Please Turn On Your Location
                  </p>
                  <p className="text-amber-200/90 mt-0.5">
                    {locationSharingError || 'Turn on your GPS location so your live field position is shared with Admin and your Project Coordinator.'}
                  </p>
                </div>
              </div>
              <button
                onClick={requestAndShareLocation}
                disabled={sharingLocation}
                className="px-3.5 py-2 rounded-lg bg-gradient-to-r from-amber-500 to-amber-600 hover:from-amber-400 hover:to-amber-500 text-slate-950 font-bold text-xs shadow-md transition flex items-center gap-1.5 shrink-0 cursor-pointer disabled:opacity-60"
              >
                {sharingLocation ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Navigation className="w-3.5 h-3.5" />}
                <span>{sharingLocation ? 'Turning On GPS...' : 'Turn On Location'}</span>
              </button>
            </div>
          )}

          {isSalesExecutive && user?.gps_enabled && gpsPermissionState !== 'DENIED' && (
            <div className="px-3.5 py-2 rounded-xl bg-emerald-950/50 border border-emerald-500/30 flex flex-wrap items-center justify-between gap-2 text-[11px] text-emerald-300">
              <div className="flex items-center gap-2">
                <CheckCircle2 className="w-3.5 h-3.5 text-emerald-400 shrink-0" />
                <span>
                  <strong className="text-emerald-200">Location Turned On:</strong> Your live GPS location is being shared with <strong className="text-white">Admin & Coordinator</strong>
                  {user?.current_latitude && user?.current_longitude && (
                    <span className="ml-2 font-mono text-emerald-300/80">
                      ({Number(user.current_latitude).toFixed(4)}, {Number(user.current_longitude).toFixed(4)})
                    </span>
                  )}
                </span>
              </div>
              <div className="flex items-center gap-2">
                <button
                  onClick={requestAndShareLocation}
                  disabled={sharingLocation}
                  className="px-2.5 py-1 rounded-md bg-emerald-900/60 hover:bg-emerald-800/80 border border-emerald-500/30 text-emerald-200 font-semibold cursor-pointer"
                >
                  {sharingLocation ? 'Updating...' : 'Update Now'}
                </button>
                <button
                  onClick={stopLocationSharing}
                  className="px-2.5 py-1 rounded-md bg-slate-900/70 hover:bg-slate-800 border border-slate-700 text-slate-300 cursor-pointer"
                >
                  Turn Off
                </button>
              </div>
            </div>
          )}

          {renderContent()}
        </main>
      </div>

      {/* Turn On Location Prompt Modal for Sales Executive on Login */}
      {isSalesExecutive && locationPromptOpen && (
        <div className="fixed inset-0 z-50 bg-black/80 backdrop-blur-sm flex items-center justify-center p-4">
          <div className="w-full max-w-md rounded-2xl bg-[#0c1222] border border-amber-500/40 shadow-2xl overflow-hidden">
            <div className="p-5 bg-gradient-to-r from-amber-500/15 via-[#101c3d] to-[#0c1222] border-b border-[#1a2749] flex items-center justify-between">
              <div className="flex items-center gap-2.5">
                <div className="w-10 h-10 rounded-xl bg-amber-500/20 border border-amber-500/40 flex items-center justify-center text-amber-400">
                  <MapPin className="w-5 h-5" />
                </div>
                <div>
                  <h3 className="text-base font-bold text-white">Turn On Your Location</h3>
                  <p className="text-[11px] text-amber-300 font-semibold">Live Field Location Sharing</p>
                </div>
              </div>
              <button
                onClick={() => {
                  dismissLocationPrompt();
                  setLocationPromptOpen(false);
                }}
                className="p-1.5 rounded-lg text-slate-400 hover:text-white hover:bg-[#1a2749] cursor-pointer"
                aria-label="Close location prompt"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            <div className="p-5 space-y-4 text-xs">
              <p className="text-slate-200 leading-relaxed">
                Welcome, <strong className="text-white">{user?.first_name || user?.username}</strong>! Please turn on your browser/device location so your live GPS position can be shared with your <strong className="text-amber-300">Project Coordinator</strong> and <strong className="text-amber-300">Admin</strong>.
              </p>

              {locationSharingError && (
                <div className="p-3 rounded-xl bg-rose-950/70 border border-rose-500/50 flex items-start gap-2 text-rose-200">
                  <AlertCircle className="w-4 h-4 text-rose-400 shrink-0 mt-0.5" />
                  <span>{locationSharingError}</span>
                </div>
              )}

              <div className="p-3 rounded-xl bg-[#070c18] border border-[#1a2749] text-slate-400 space-y-1">
                <p className="font-semibold text-slate-300">What happens when you turn on location:</p>
                <p>• Your browser will ask to allow location access.</p>
                <p>• Your live GPS coordinates sync automatically to Admin & Coordinator maps.</p>
              </div>

              <div className="flex flex-col sm:flex-row items-stretch sm:items-center gap-2.5 pt-1">
                <button
                  onClick={requestAndShareLocation}
                  disabled={sharingLocation}
                  className="flex-1 py-2.5 px-4 rounded-xl bg-gradient-to-r from-emerald-500 to-teal-600 hover:from-emerald-400 hover:to-teal-500 text-slate-950 font-bold text-xs shadow-lg transition flex items-center justify-center gap-2 cursor-pointer disabled:opacity-60"
                >
                  {sharingLocation ? (
                    <>
                      <Loader2 className="w-4 h-4 animate-spin" />
                      <span>Turning On Location...</span>
                    </>
                  ) : (
                    <>
                      <Navigation className="w-4 h-4" />
                      <span>Turn On Location & Share</span>
                    </>
                  )}
                </button>
                <button
                  onClick={dismissLocationPrompt}
                  disabled={sharingLocation}
                  className="py-2.5 px-4 rounded-xl bg-[#111e3f] hover:bg-[#1a2c5b] border border-[#1a2c5b] text-slate-300 font-semibold text-xs transition cursor-pointer"
                >
                  Later
                </button>
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};

function App() {
  return (
    <AuthProvider>
      <MainLayout />
    </AuthProvider>
  );
}

export default App;
