import React from "react";
import { Link } from "react-router-dom";
import AppLayout from "@/layouts/AppLayout";
import Button from "@/components/ui/button";

export default function NotFoundPage() {
  return (
    <AppLayout size="content" className="flex flex-col justify-center">
      <div className="torn bg-copy px-6 pb-8 pt-10 sm:px-10">
        <h1 className="text-4xl font-bold">This page does not exist</h1>
        <p className="mt-2 max-w-[44ch] text-lg text-ink-secondary">The link may be old, or the report may have been deleted.</p>
        <div className="mt-6 flex flex-wrap gap-3">
          <Button as={Link} to="/">Go to the home page</Button>
          <Button variant="secondary" as={Link} to="/history">Your reports</Button>
        </div>
      </div>
    </AppLayout>
  );
}
