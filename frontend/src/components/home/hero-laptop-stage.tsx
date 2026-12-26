"use client";

import React from "react";
import { motion } from "framer-motion";
import { EASE_APPLE } from "@/components/motion/motion-primitives";

export function HeroLaptopStage({ ready = true }: { ready?: boolean }) {
  return (
    <motion.div
      initial={{ opacity: 0, y: 16, scale: 0.98 }}
      animate={ready ? { opacity: 1, y: 0, scale: 1 } : { opacity: 0, y: 16, scale: 0.98 }}
      transition={{ duration: 0.58, delay: ready ? 0.1 : 0, ease: EASE_APPLE }}
      className="relative mx-auto w-full max-w-[660px] select-none overflow-visible"
      aria-hidden="true"
    >
      {/* Delicate ambient studio halo (clipped safely inside mobile bounds) */}
      <div
        className="pointer-events-none absolute inset-x-0 -top-4 bottom-0 overflow-hidden rounded-2xl opacity-50 blur-3xl"
        style={{
          background:
            "radial-gradient(ellipse 62% 48% at 50% 48%, rgba(94, 168, 167, 0.14), rgba(244, 244, 245, 0.04) 45%, transparent 72%)",
        }}
      />

      {/* Seamless studio stage container */}
      <div
        className="relative overflow-hidden rounded-2xl border border-[var(--border-subtle)] bg-[#0a0a0b]"
        style={{ boxShadow: "var(--shadow-stage)" }}
      >
        <div className="relative aspect-[16/7.6] w-full overflow-hidden">
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img
            src="/images/hero-laptop.jpg"
            alt=""
            className="h-full w-full object-cover object-center transition-transform duration-700 ease-out hover:scale-[1.015]"
          />
          {/* Subtle top/bottom vignette blending cleanly into canvas */}
          <div
            className="pointer-events-none absolute inset-0"
            style={{
              background:
                "linear-gradient(180deg, rgba(10,10,11,0.18) 0%, transparent 24%, transparent 74%, rgba(10,10,11,0.68) 100%)",
            }}
          />
        </div>
      </div>

      {/* Subtle grounded hairline horizon shadow */}
      <div
        className="mx-auto mt-1 h-px w-2/3 opacity-60"
        style={{
          background:
            "linear-gradient(90deg, transparent, rgba(255,255,255,0.18), transparent)",
        }}
      />
    </motion.div>
  );
}
