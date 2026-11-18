build_lib(
  LIBNAME nr-slicing
  SOURCE_FILES
    model/nr-mac-scheduler-ofdma-sliced-pf.cc
    model/trace-poisson-client.cc
  HEADER_FILES
    model/nr-mac-scheduler-ofdma-sliced-pf.h
    model/trace-poisson-client.h
  LIBRARIES_TO_LINK ${libnr}
)
