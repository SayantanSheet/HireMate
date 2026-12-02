"use client";
import { Suspense } from "react";
import AuthForm from "@/components/AuthForm";
import { Loading } from "@/components/ui";

// useSearchParams (for ?next=) must sit inside <Suspense> for `next build`.
export default function LoginPage() {
  return (
    <Suspense fallback={<Loading />}>
      <AuthForm mode="login" />
    </Suspense>
  );
}
