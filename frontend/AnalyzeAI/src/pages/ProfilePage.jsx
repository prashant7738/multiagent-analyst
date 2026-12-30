import React from "react";
import { Link, useNavigate } from "react-router-dom";
import { LogOut, Plus } from "lucide-react";
import AppLayout from "@/layouts/AppLayout";
import ApiKeysPanel from "@/components/ApiKeysPanel";
import JobList, { JobListLoading } from "@/components/JobList";
import Button from "@/components/ui/button";
import useJobHistory from "@/hooks/useJobHistory";
import { useAuth } from "@/contexts/AuthContext";

export default function ProfilePage() {
  const navigate = useNavigate();
  const { user, logout } = useAuth(); // the route is only reachable when signed in
  const { jobs, loading, error } = useJobHistory();
  const joinedYear = user?.joinedDate ? new Date(user.joinedDate).getFullYear() : null;

  return (
    <AppLayout>
      <div className="flex flex-wrap items-center justify-between gap-6">
        <div className="min-w-0">
          <h1 className="text-3xl font-bold [overflow-wrap:anywhere]">{user?.name}</h1>
          <p className="mt-1 text-ink-secondary [overflow-wrap:anywhere]">{user?.email}</p>
          {joinedYear && <p className="text-sm text-ink-muted">Member since {joinedYear}</p>}
        </div>
        <div className="flex gap-3">
          <Button as={Link} to="/analyze"><Plus size={16} aria-hidden="true" /> New analysis</Button>
          <Button variant="secondary" onClick={() => { logout(); navigate("/"); }}>
            <LogOut size={16} aria-hidden="true" /> Log out
          </Button>
        </div>
      </div>

      <section className="mt-12">
        <div className="mb-4 flex items-baseline justify-between gap-4">
          <h2 className="text-xl font-semibold">Recent analyses</h2>
          {jobs.length > 0 && (
            <Link to="/history" className="text-sm font-medium text-accent-ink underline-offset-4 hover:underline">
              See all {jobs.length}
            </Link>
          )}
        </div>
        {loading ? (
          <JobListLoading />
        ) : error ? (
          <p role="alert" className="text-sm text-danger">{error}</p>
        ) : jobs.length > 0 ? (
          <JobList jobs={jobs.slice(0, 5)} />
        ) : (
          <p className="text-ink-secondary">Nothing here yet. Upload a sales file to make your first report.</p>
        )}
      </section>

      <ApiKeysPanel />
    </AppLayout>
  );
}
