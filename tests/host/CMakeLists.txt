# Host-side checks.
#
# These must run without VitaSDK. Python is the only host dependency.

find_package(Python3 COMPONENTS Interpreter REQUIRED)

add_custom_target(host_tests
  COMMAND ${CMAKE_COMMAND} -E env
          "PYTHONPATH=${CMAKE_SOURCE_DIR}"
          ${Python3_EXECUTABLE} -m unittest discover
          -s ${CMAKE_CURRENT_SOURCE_DIR}
          -p "test_*.py"
          -v
  WORKING_DIRECTORY ${CMAKE_SOURCE_DIR}
  COMMENT "Running RenPy-Vita host tests"
  VERBATIM
)
