"use client";
import { Suspense } from "react";
import AuthForm from "@/components/AuthForm";
import { Loading } from "@/components/ui";

// useSearchParams (for ?next=) must sit inside <Suspense> for `next build`.
export default function SignupPage() {
  return (
    <Suspense fallback={<Loading />}>
      <AuthForm mode="signup" />
    </Suspense>
  );
}
