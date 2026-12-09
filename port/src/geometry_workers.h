#pragma once
#include <cstdint>

#if defined(_WIN32) && (defined(_M_X64) || defined(__x86_64__))
#include <rex/ppc.h>

class Ch2k8GeometryModelLease {
 public:
  explicit Ch2k8GeometryModelLease(uint32_t descriptor);
  ~Ch2k8GeometryModelLease();
  Ch2k8GeometryModelLease(const Ch2k8GeometryModelLease&) = delete;
  Ch2k8GeometryModelLease& operator=(const Ch2k8GeometryModelLease&) = delete;

 private:
  unsigned slot_;
};

class Ch2k8InlineGeometryLease {
 public:
  Ch2k8InlineGeometryLease();
  ~Ch2k8InlineGeometryLease();
  Ch2k8InlineGeometryLease(const Ch2k8InlineGeometryLease&) = delete;
  Ch2k8InlineGeometryLease& operator=(const Ch2k8InlineGeometryLease&) = delete;

 private:
  bool acquired_;
};

void Ch2k8RememberGeometryModel(uint32_t descriptor);
void Ch2k8BeginNativeGeometryBatch();
void Ch2k8EndNativeGeometryBatch(unsigned channel);
bool Ch2k8RunNativeGeometry(PPCContext& ctx, uint8_t* base);
#endif
