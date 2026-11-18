set(slicing_examples
    slicing-quota-validation
    slicing-scenario
)

foreach(
  example
  ${slicing_examples}
)
  build_lib_example(
    NAME ${example}
    SOURCE_FILES ${example}.cc
    LIBRARIES_TO_LINK ${libnr-slicing}
                      ${libnr}
  )
endforeach()
