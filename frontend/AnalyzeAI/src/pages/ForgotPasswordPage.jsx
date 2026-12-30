import React from "react";
import { Link } from "react-router-dom";
import AppLayout from "@/layouts/AppLayout";
import Button from "@/components/ui/button";

/** There is no automatic reset yet, so this says what to do instead of pretending to send an email. */
export default function ForgotPasswordPage() {
  return (
    <AppLayout size="form" className="flex flex-col justify-center">
      <h1 className="text-4xl font-bold">Reset your password</h1>
      <p className="mt-3 text-lg text-ink-secondary">
        Passwords cannot be reset automatically yet. Contact the project team, who will check it is you and reset the account.
      </p>
      <Button variant="secondary" as={Link} to="/login" className="mt-8 self-start">Back to sign in</Button>
    </AppLayout>
  );
}
