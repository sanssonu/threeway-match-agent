# Lambda container for the decision handler (threeway.handler.lambda_handler).
# Only the runtime dependencies are installed: the WeasyPrint/OpenCV packages are for the
# synthetic-data generator and are not needed to decide an invoice.
FROM public.ecr.aws/lambda/python:3.12

RUN pip install --no-cache-dir "pydantic>=2.7" "pyyaml>=6.0" "numpy>=1.26" "scipy>=1.13" \
    "rapidfuzz>=3.9" "pypdfium2>=4.30" "pillow>=10.3"

# rules.py finds config/ at <root>/config relative to <root>/src/threeway
COPY src ${LAMBDA_TASK_ROOT}/src
COPY config ${LAMBDA_TASK_ROOT}/config
ENV PYTHONPATH=${LAMBDA_TASK_ROOT}/src

CMD ["threeway.handler.lambda_handler"]
